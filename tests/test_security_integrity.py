"""Security regression checks on a temporary SQLite database; no production access."""
import json
import sqlite3
import tempfile
import threading
import unittest
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
from http.server import ThreadingHTTPServer
from pathlib import Path
from unittest.mock import patch
from urllib.request import Request, urlopen
from urllib.error import HTTPError
import app

class IntegrityTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.original_db = app.DB_PATH
        app.DB_PATH = Path(self.tmp.name)/"security.sqlite3"
        app.init_database()
        self.server = ThreadingHTTPServer(("127.0.0.1",0),app.FutScoresHandler)
        self.thread = threading.Thread(target=self.server.serve_forever,daemon=True)
        self.thread.start()
        self.url=f"http://127.0.0.1:{self.server.server_port}"
        self.player=self.login("torcedor@futscores.com","torcida123")
        self.admin=self.login("admin@futscores.com","admin123")
        now=datetime.now(timezone.utc)
        with app.connect_db() as db:
            self.uid=db.execute("SELECT id FROM users WHERE email='torcedor@futscores.com'").fetchone()[0]
            self.other=db.execute("SELECT id FROM users WHERE role='player' AND id<>? LIMIT 1",(self.uid,)).fetchone()[0]
            self.rid=db.execute("INSERT INTO rounds(name,date_range,status,prize_cents) VALUES ('Teste segurança','2027','active',1000) RETURNING id").fetchone()[0]
            self.ids=[]
            for event in ("987654321","987654322"):
                mid=db.execute("INSERT INTO matches(round_id,starts_at,home_team,away_team,sofascore_id) VALUES (?,?,?,?,?) RETURNING id",(self.rid,(now+timedelta(days=1)).isoformat(),"Ceará","Fortaleza",event)).fetchone()[0]
                self.ids.append(mid)
            for uid in (self.uid,self.other):
                db.execute("INSERT INTO wallet_transactions(user_id,amount_cents,kind,description) VALUES (?,5000,'manual_credit','Teste')",(uid,))
                db.execute("INSERT INTO payments(round_id,user_id,paid,paid_at) VALUES (?,?,1,?)",(self.rid,uid,(now-timedelta(days=2)).isoformat()))
            db.execute("INSERT INTO app_settings(key,value) VALUES ('pix_key','test@example.com') ON CONFLICT(key) DO UPDATE SET value=excluded.value")

    def tearDown(self):
        self.server.shutdown();self.server.server_close();self.thread.join()
        app.DB_PATH=self.original_db;self.tmp.cleanup()
    def login(self,email,password):
        req=Request(self.url+"/api/login",data=json.dumps(dict(email=email,password=password)).encode(),headers={"Content-Type":"application/json"})
        with urlopen(req) as r: return r.headers["Set-Cookie"].split(";")[0]
    def req(self,path,method="GET",data=None,cookie=None,headers=None):
        req=Request(self.url+path,method=method,data=json.dumps(data).encode() if data is not None else None,
            headers={"Content-Type":"application/json",**({"Cookie":cookie} if cookie else {}),**(headers or {})})
        try:
            with urlopen(req) as r:return r.status,json.loads(r.read())
        except HTTPError as e:
            with e:return e.code,json.loads(e.read())
    def send(self,mid,home,away,cookie=None):
        return self.req("/api/picks","PUT",{"roundId":self.rid,"picks":[{"matchId":mid,"home":home,"away":away}]},cookie or self.player)
    def kickoff(self,mid):
        with app.connect_db() as db:
            db.execute("UPDATE matches SET starts_at=? WHERE id=?",((datetime.now(timezone.utc)-timedelta(minutes=5)).isoformat(),mid))
    def test_deadline_role_database_audit_and_atomic_batch(self):
        a,b=self.ids
        self.assertEqual(self.send(a,0,0)[0],200)
        self.assertEqual(self.send(a,2,1)[0],200)
        self.assertEqual(self.send(b,1,0,self.admin)[0],403)
        self.assertEqual(self.req("/api/boost","PUT",{"roundId":self.rid,"matchId":a},self.player)[0],200)
        self.assertEqual(self.send(b,"1",0)[0],400)
        upcoming=self.req(f"/api/state?roundId={self.rid}",cookie=self.player)[1]
        self.assertEqual(upcoming["round"]["matches"][0]["otherPicks"],[])
        self.kickoff(a)
        self.assertEqual(self.send(a,3,2)[0],409)
        self.assertEqual(self.req("/api/boost","PUT",{"roundId":self.rid,"matchId":b},self.player)[0],409)
        self.assertEqual(self.req("/api/picks","PUT",{"roundId":self.rid,"picks":[{"matchId":b,"home":1,"away":1},{"matchId":a,"home":3,"away":0}]},self.player)[0],409)
        with app.connect_db() as db:
            self.assertIsNone(db.execute("SELECT 1 FROM picks WHERE match_id=?",(b,)).fetchone())
            self.assertEqual(tuple(db.execute("SELECT home_score,away_score FROM picks WHERE match_id=?",(a,)).fetchone()),(2,1))
            changes=db.execute("SELECT operation,previous_home,new_home FROM pick_integrity_log WHERE match_id=? ORDER BY id",(a,)).fetchall()
            self.assertEqual([tuple(r) for r in changes],[("INSERT",None,0),("UPDATE",0,2)])
        for sql,params in (
            ("INSERT INTO picks(user_id,match_id,home_score,away_score) VALUES (?,?,2,1)",(self.other,a)),
            ("UPDATE picks SET home_score=9 WHERE match_id=?",(a,)),
            ("DELETE FROM picks WHERE match_id=?",(a,)),
            ("UPDATE round_boosters SET match_id=? WHERE round_id=? AND user_id=?",(b,self.rid,self.uid)),
            ("UPDATE matches SET starts_at=? WHERE id=?",((datetime.now(timezone.utc)+timedelta(days=1)).isoformat(),a)),
        ):
            with self.assertRaisesRegex(sqlite3.IntegrityError,"FUTSCORES_PICK_LOCKED"):
                with app.connect_db() as db:db.execute(sql,params)
        self.assertEqual(self.send(b,1,0)[0],200)
        with self.assertRaisesRegex(sqlite3.IntegrityError,"FUTSCORES_AUDIT_IMMUTABLE"):
            with app.connect_db() as db:
                db.execute("UPDATE pick_integrity_log SET new_home=20 WHERE match_id=?",(a,))
        # Rejected cross-origin request cannot change valid future prediction.
        self.assertEqual(self.req("/api/picks","PUT",{"roundId":self.rid,"picks":[{"matchId":b,"home":9,"away":9}]},self.player,{"Origin":"https://other.example"})[0],403)
        self.assertEqual(self.req("/api/picks","PUT",{"roundId":self.rid,"picks":[]},self.player,{"Content-Type":"text/plain"})[0],415)
    def test_deadline_after_precheck_blocks_write_at_db(self):
        a=self.ids[0]
        self.kickoff(a)
        # Mock Python clock predicate only; actual database clock still rejects write.
        with patch("app.match_has_started",return_value=False):
            self.assertEqual(self.send(a,1,1)[0],409)
        with app.connect_db() as db:self.assertIsNone(db.execute("SELECT 1 FROM picks WHERE match_id=?",(a,)).fetchone())
    def test_receipt_idempotency_verified_and_duplicate(self):
        # Set actual payment key used by renderer.
        with app.connect_db() as db:
            db.execute("INSERT INTO app_settings(key,value) VALUES ('pix_payment_key','test@example.com') ON CONFLICT(key) DO UPDATE SET value=excluded.value")
        self.assertEqual(self.req("/api/wallet/deposits","POST",{"amount":"10.001","paymentReference":"E12345678"},self.player)[0],400)
        st,d=self.req("/api/wallet/deposits","POST",{"amount":"10.00","paymentReference":"E12345678"},self.player)
        self.assertEqual(st,201,d)
        dep=d["depositId"]
        st,d=self.req("/api/wallet/deposits","POST",{"amount":"10.00","paymentReference":"e12345678"},self.player)
        self.assertEqual((st,d["depositId"]),(200,dep))
        self.assertEqual(self.req(f"/api/admin/wallet-deposits/{dep}/approve","POST",{},self.admin)[0],400)
        with app.connect_db() as db:
            other_dep=db.execute("INSERT INTO wallet_deposits(user_id,amount_cents,method,payment_reference) VALUES (?,1000,'pix','E12345678') RETURNING id",(self.other,)).fetchone()[0]
        approval={"paymentReference":"E12345678","confirmedReceived":True}
        with ThreadPoolExecutor(max_workers=2) as pool:
            statuses=list(pool.map(lambda i:self.req(f"/api/admin/wallet-deposits/{i}/approve","POST",approval,self.admin)[0],[dep,other_dep]))
        self.assertCountEqual(statuses,[200,409])
        with app.connect_db() as db:
            self.assertEqual(db.execute("SELECT count(*) FROM wallet_transactions WHERE kind='deposit'").fetchone()[0],1)
            self.assertEqual(db.execute("SELECT count(*) FROM wallet_deposit_receipts").fetchone()[0],1)
    def test_live_provider_scope_and_shared_cache(self):
        with patch("app.fetch_apifootball_event",return_value={"eventId":987654321,"statusType":"finished","homeScore":2,"awayScore":1}) as provider:
            self.assertEqual(self.req("/api/live-score/123456","GET",cookie=self.player)[0],403)
            self.assertEqual(self.req("/api/live-score/987654321","GET",cookie=self.player)[0],403)
            self.assertEqual(provider.call_count,0)
            self.kickoff(self.ids[0])
            self.assertEqual(self.req("/api/live-score/987654321","GET",cookie=self.player)[0],200)
            self.assertEqual(self.req("/api/live-score/987654321","GET",cookie=self.player)[0],200)
            self.assertEqual(provider.call_count,1)
    def test_existing_data_survives_idempotent_migration(self):
        self.assertEqual(self.send(self.ids[0],3,0)[0],200)
        self.kickoff(self.ids[0])
        app.init_database()
        with app.connect_db() as db:
            self.assertEqual(db.execute("SELECT home_score FROM picks WHERE match_id=?",(self.ids[0],)).fetchone()[0],3)
            self.assertEqual(db.execute("SELECT count(*) FROM pick_integrity_log WHERE match_id=?",(self.ids[0],)).fetchone()[0],1)

if __name__=="__main__":unittest.main()
