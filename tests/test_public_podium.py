"""Public last-pool podium: real ranks, recorded prizes, cross-season chronology."""
import json
import tempfile
import threading
import unittest
from datetime import datetime, timedelta, timezone
from http.server import ThreadingHTTPServer
from pathlib import Path
from urllib.request import urlopen
from unittest.mock import patch
import app


class PublicPodiumTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.old_path = app.DB_PATH
        app.DB_PATH = Path(self.temp.name) / "podium.sqlite"
        app.init_database()
        app.invalidate_public_cache()
        self.now = datetime.now(timezone.utc)
        with app.connect_db() as db:
            self.admin = db.execute("SELECT id FROM users WHERE role='admin'").fetchone()[0]
            self.players = [row[0] for row in db.execute("SELECT id FROM users WHERE role='player' ORDER BY id LIMIT 4")]

    def tearDown(self):
        app.invalidate_public_cache()
        app.DB_PATH = self.old_path
        self.temp.cleanup()

    def create_pool(self, db, *, name, days=3, competition=False, complete=True, closed=True, tied=False):
        comp_id = None
        if competition:
            comp_id = db.execute("""INSERT INTO competitions(name,season,round_count,prize_pool_cents,entry_fee_cents,payout_percentages)
                VALUES (?,'2026',1,0,1000,'[60,30,10]') RETURNING id""", (name,)).fetchone()[0]
        rid = db.execute("""INSERT INTO rounds(name,date_range,status,prize_cents,competition_id,competition_round_number,admin_fee_percent,payout_percentages)
            VALUES (?, '2026', 'active', ?, ?, ?, 10, '[60,30,10]') RETURNING id""",
            (name, 0 if competition else 1000, comp_id, 1 if competition else None)).fetchone()[0]
        mid = db.execute("""INSERT INTO matches(round_id,starts_at,home_team,away_team)
            VALUES (?,?,'Ceará','Fortaleza') RETURNING id""", (rid,(self.now+timedelta(days=1)).isoformat())).fetchone()[0]
        for uid, score in zip(self.players, [(2,1),(2,1) if tied else (1,0),(1,0) if tied else (0,2),(0,3)]):
            stamp = (self.now-timedelta(days=20)).isoformat()
            if comp_id:
                db.execute("INSERT INTO competition_participants(competition_id,user_id,paid,paid_at) VALUES (?,?,1,?)",(comp_id,uid,stamp))
            else:
                db.execute("INSERT INTO payments(round_id,user_id,paid,paid_at) VALUES (?,?,1,?)",(rid,uid,stamp))
            db.execute("INSERT INTO picks(user_id,match_id,home_score,away_score) VALUES (?,?,?,?)",(uid,mid,*score))
        db.execute("UPDATE matches SET starts_at=?,home_result=?,away_result=? WHERE id=?",
                   ((self.now-timedelta(days=days)).isoformat(),2 if complete else None,1 if complete else None,mid))
        db.execute("UPDATE rounds SET status='finished' WHERE id=?",(rid,))
        if comp_id and closed:
            db.execute("UPDATE competitions SET status='finished' WHERE id=?",(comp_id,))
        return comp_id, rid

    def audit_close(self, db, entity_type, entity_id, hours):
        data = {"statusBefore":"active","statusAfter":"finished"} if entity_type=="round" else {"name":"Temporada"}
        db.execute("""INSERT INTO admin_audit_log(actor_id,actor_name,action,entity_type,entity_id,details,created_at)
            VALUES (?,'Admin',?,?,?,?,?)""",
            (self.admin,"updated" if entity_type=="round" else "finished",entity_type,str(entity_id),
             json.dumps(data), (self.now-timedelta(hours=hours)).isoformat()))

    def test_latest_weekly_ties_real_payouts_and_private_fields(self):
        with app.connect_db() as db:
            _, rid = self.create_pool(db,name="Semanal oficial",tied=True)
            for uid,cents in zip(self.players,[1600,1600,400]):
                db.execute("INSERT INTO prize_payouts(round_id,user_id,amount_cents,paid_at) VALUES (?,?,?,?)",
                           (rid,uid,cents,self.now.isoformat()))
            # Receipt takes precedence over match date.
            self.audit_close(db,"round",rid,4)
            _, incomplete = self.create_pool(db,name="Arquivado sem resultados",days=1,complete=False)
            self.audit_close(db,"round",incomplete,1)
            self.create_pool(db,name="Temporada em andamento",days=1,competition=True,closed=False)
            result = app.make_public_latest_podium(db)
        self.assertEqual(result["id"],rid)
        self.assertEqual(result["kind"],"weekly")
        self.assertEqual([x["rank"] for x in result["standings"]],[1,1,3])
        self.assertEqual([x["payoutCents"] for x in result["standings"]],[1600,1600,400])
        self.assertEqual(set(result["standings"][0]),{"rank","name","team","points","exact","outcomeCorrect","payoutCents"})

    def test_competition_selected_by_official_closure_not_ids_or_kickoff(self):
        with app.connect_db() as db:
            comp, rid = self.create_pool(db,name="Temporada finalizada",days=10,competition=True)
            self.audit_close(db,"competition",comp,1)
            _, weekly = self.create_pool(db,name="Semanal anterior",days=1)
            self.audit_close(db,"round",weekly,2)
            result = app.make_public_latest_podium(db)
        self.assertEqual((result["kind"],result["id"]),("competition",comp))
        self.assertTrue(result["standings"])
        self.assertTrue(all(x["payoutCents"]==0 for x in result["standings"])) # no projections
        self.assertEqual(result["period"],"2026")

    def test_settlement_receipt_overrides_old_audit_and_legacy_uses_calendar(self):
        with app.connect_db() as db:
            _, first = self.create_pool(db,name="Mais antigo pelo calendário",days=4)
            _, second = self.create_pool(db,name="Mais recente pelo calendário",days=1)
            self.assertEqual(app.make_public_latest_podium(db)["id"],second)
            self.audit_close(db,"round",first,5)
            self.audit_close(db,"round",second,4)
            db.execute("""INSERT INTO pool_settlements(round_id,competition_id,admin_id,gross_cents,commission_cents,prize_cents,eligible_ids,settled_at)
                VALUES (?,NULL,?,0,0,0,?,?)""",(first,self.admin,json.dumps(self.players),self.now.isoformat()))
            self.assertEqual(app.make_public_latest_podium(db)["id"],first)

    def test_empty_and_public_api_cache(self):
        with app.connect_db() as db:
            db.execute("UPDATE rounds SET status='active'")
            self.assertIsNone(app.make_public_latest_podium(db))
        server=ThreadingHTTPServer(("127.0.0.1",0),app.FutScoresHandler)
        thread=threading.Thread(target=server.serve_forever,daemon=True)
        thread.start()
        try:
            url=f"http://127.0.0.1:{server.server_port}/api/public/podium"
            with patch.object(app,"make_public_latest_podium",wraps=app.make_public_latest_podium) as builder:
                for _ in range(2):
                    with urlopen(url) as response:
                        self.assertEqual(json.load(response),{"podium":None})
                self.assertEqual(builder.call_count,1)
                app.invalidate_public_cache()
                with urlopen(url) as response:
                    self.assertEqual(response.status,200)
                self.assertEqual(builder.call_count,2)
            with urlopen(f"http://127.0.0.1:{server.server_port}/static/public-podium-stadium.webp") as response:
                self.assertEqual(response.headers.get_content_type(),"image/webp")
                self.assertEqual(response.read(),(app.ROOT/"static/public-podium-stadium.webp").read_bytes())
        finally:
            server.shutdown();server.server_close();thread.join()


if __name__=="__main__":
    unittest.main()
