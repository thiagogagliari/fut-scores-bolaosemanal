"""Financial liquidation: isolated SQLite, real HTTP requests, no remote money/push."""
import json
import sqlite3
import tempfile
import threading
import unittest
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
from http.server import ThreadingHTTPServer
from pathlib import Path
from urllib.error import HTTPError
from urllib.request import Request, urlopen
from unittest.mock import Mock, patch
import app


class SettlementTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.original = app.DB_PATH
        app.DB_PATH = Path(self.tmp.name) / "test.sqlite"
        app.init_database()
        self.server = ThreadingHTTPServer(("127.0.0.1", 0), app.FutScoresHandler)
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()
        self.url = f"http://127.0.0.1:{self.server.server_port}"
        self.push = patch.object(app, "send_push", return_value=True)
        self.push_mock = self.push.start()
        self.admin = self.login("admin@futscores.com", "admin123")
        self.player = self.login("torcedor@futscores.com", "torcida123")
        with app.connect_db() as db:
            self.admin_id = db.execute("SELECT id FROM users WHERE role='admin'").fetchone()[0]
            self.players = [r[0] for r in db.execute("SELECT id FROM users WHERE role='player' ORDER BY id LIMIT 3")]
            self.no_pick_player = db.execute("SELECT id FROM users WHERE role='player' ORDER BY id LIMIT 1 OFFSET 3").fetchone()[0]
            db.execute("UPDATE rounds SET status='finished' WHERE status='active'")
        self.now = datetime.now(timezone.utc)

    def tearDown(self):
        self.server.shutdown()
        self.server.server_close()
        self.thread.join()
        self.push.stop()
        app.DB_PATH = self.original
        self.tmp.cleanup()

    def login(self, email, password):
        request = Request(self.url+"/api/login", data=json.dumps({"email":email,"password":password}).encode(),
                          headers={"Content-Type":"application/json"})
        with urlopen(request) as response:
            return response.headers["Set-Cookie"].split(";")[0]

    def request(self, path, method="GET", body=None, cookie=None):
        request = Request(self.url+path, method=method, data=json.dumps(body).encode() if body is not None else None,
                          headers={"Content-Type":"application/json","Cookie":cookie or self.admin})
        try:
            with urlopen(request) as response: return response.status, json.load(response)
        except HTTPError as error:
            with error: return error.code, json.load(error)

    def setup_pool(self, season=False, num=3, funded=True, complete=True, percentages="[60,30,10]"):
        with app.connect_db() as db:
            comp = None
            if season:
                comp = db.execute("""INSERT INTO competitions(name,season,round_count,prize_pool_cents,entry_fee_cents,payout_percentages)
                    VALUES ('Teste temporada','2027',2,0,5000,?) RETURNING id""", (percentages,)).fetchone()[0]
            rounds = []
            matches = []
            for i in range(2 if season else 1):
                rid = db.execute("""INSERT INTO rounds(name,date_range,status,prize_cents,competition_id,competition_round_number,admin_fee_percent,payout_percentages)
                    VALUES (?, '2027', 'active', ?, ?, ?, ?, ?) RETURNING id""",
                    (f"Teste rodada {i+1}",0 if season else 1000,comp,i+1 if comp else None,0 if season else 10,percentages)).fetchone()[0]
                rounds.append(rid)
                mid = db.execute("INSERT INTO matches(round_id,starts_at,home_team,away_team) VALUES (?,?,?,?) RETURNING id",
                                 (rid,(self.now+timedelta(days=1+i)).isoformat(),"Ceará","Fortaleza")).fetchone()[0]
                matches.append(mid)
            for index, uid in enumerate(self.players[:num]):
                fee = 5000 if season else 1000
                db.execute("INSERT INTO wallet_transactions(user_id,amount_cents,kind,description) VALUES (?,?,'manual_credit','Teste')",(uid,fee))
                stamp = (self.now-timedelta(days=2)).isoformat()
                if season:
                    db.execute("INSERT INTO competition_participants(competition_id,user_id,paid,paid_at) VALUES (?,?,1,?)",(comp,uid,stamp))
                    key=f"entry:competition:{comp}:{uid}"
                else:
                    db.execute("INSERT INTO payments(round_id,user_id,paid,paid_at) VALUES (?,?,1,?)",(rounds[0],uid,stamp))
                    key=f"entry:round:{rounds[0]}:{uid}"
                if funded:
                    db.execute("INSERT INTO wallet_transactions(user_id,amount_cents,kind,description,reference_key) VALUES (?,?,'entry','Teste',?)",(uid,-fee,key))
                for mid in matches:
                    score=[(2,1),(1,0),(0,2)][index]
                    db.execute("INSERT INTO picks(user_id,match_id,home_score,away_score) VALUES (?,?,?,?)",(uid,mid,*score))
            for mid in matches:
                db.execute("UPDATE matches SET starts_at=?,home_result=?,away_result=? WHERE id=?",
                           ((self.now-timedelta(hours=1)).isoformat(),2 if complete else None,1 if complete else None,mid))
        return comp, rounds, matches

    def finish(self, rid, season=False, cookie=None):
        with app.connect_db() as db:
            r=db.execute("SELECT * FROM rounds WHERE id=?",(rid,)).fetchone()
        return self.request(f"/api/admin/rounds/{rid}","PUT",
                            {"name":r["name"],"dateRange":r["date_range"],"prizeCents":r["prize_cents"],"status":"finished"},cookie)

    def assert_unsettled(self, rid):
        with app.connect_db() as db:
            self.assertEqual(db.execute("SELECT status FROM rounds WHERE id=?",(rid,)).fetchone()[0],"active")
            self.assertEqual(db.execute("SELECT COUNT(*) FROM pool_settlements").fetchone()[0],0)
            self.assertEqual(db.execute("SELECT COUNT(*) FROM wallet_transactions WHERE kind='prize' OR reference_key LIKE 'commission:%'").fetchone()[0],0)

    def test_weekly_concurrent_idempotent_and_guards(self):
        _, rounds, matches = self.setup_pool()
        rid=rounds[0]
        self.assertEqual(self.finish(rid,cookie=self.player)[0],403)
        # Another weekly cannot silently archive the paid pool.
        self.assertEqual(self.request("/api/admin/rounds","POST",{"name":"Outra","dateRange":"2027","prizeCents":1000})[0],201)
        self.assert_unsettled(rid)
        with ThreadPoolExecutor(max_workers=2) as pool:
            results=list(pool.map(lambda _:self.finish(rid),[1,2]))
        self.assertEqual([r[0] for r in results],[200,200],results)
        self.assertEqual(sum(bool(r[1].get("alreadySettled")) for r in results),1)
        with app.connect_db() as db:
            self.assertEqual([app.wallet_balance_cents(db,u) for u in self.players],[1620,810,270])
            self.assertEqual(app.wallet_balance_cents(db,self.admin_id),300)
            self.assertEqual(db.execute("SELECT count(*) FROM prize_payouts").fetchone()[0],3)
            self.assertEqual(db.execute("SELECT count(*) FROM admin_audit_log WHERE action='pool_settled'").fetchone()[0],1)
        self.assertEqual(self.push_mock.call_count,3)
        self.assertEqual(self.request(f"/api/admin/payouts/{rid}/{self.players[0]}","PUT",{"paid":False})[0],409)
        self.assertEqual(self.request(f"/api/admin/payouts/{rid}/{self.players[0]}","PUT",{"paid":True})[0],200)
        self.assertEqual(self.request(f"/api/admin/rounds/{rid}","DELETE")[0],409)
        for sql,args in [
            ("UPDATE matches SET home_result=9 WHERE id=?", (matches[0],)),
            ("UPDATE rounds SET status='active' WHERE id=?", (rid,)),
            ("DELETE FROM prize_payouts WHERE round_id=?", (rid,)),
            ("UPDATE wallet_transactions SET amount_cents=1 WHERE reference_key=?", (f"commission:round:{rid}",)),
            ("DELETE FROM pool_settlements WHERE round_id=?", (rid,)),
            ("UPDATE payments SET paid=0 WHERE round_id=?", (rid,)),
        ]:
            with self.assertRaisesRegex(sqlite3.IntegrityError,"FUTSCORES_SETTLEMENT_LOCKED"):
                with app.connect_db() as db: db.execute(sql,args)
        # Account blocking after settlement doesn't rewrite winners or their amounts.
        with app.connect_db() as db:
            db.execute("UPDATE users SET is_blocked=1 WHERE id=?",(self.players[0],))
            summary=app.make_finished_round_summary(db,db.execute("SELECT * FROM rounds WHERE id=?",(rid,)).fetchone(),self.admin_id)
            self.assertEqual(sum(w["paidCents"] for w in summary["winners"]),2700)
        status, admin=self.request("/api/admin")
        self.assertEqual(status,200)
        report=next(r for r in admin["rounds"] if r["id"]==rid)
        self.assertEqual(report["settlement"]["commissionCents"],300)
        self.assertEqual(report["paidOutCents"],2700)
        app.init_database()
        with app.connect_db() as db: self.assertEqual(app.wallet_balance_cents(db,self.admin_id),300)

    def test_season_all_rounds_and_single_commission(self):
        comp, rounds, matches = self.setup_pool(season=True)
        path=f"/api/admin/competitions/{comp}"
        self.assertEqual(self.request(path,"PUT",{"status":"finished"})[0],409)
        for rid in rounds:
            self.assertEqual(self.finish(rid,True)[0],200)
            with app.connect_db() as db:
                self.assertEqual(app.wallet_balance_cents(db,self.admin_id),0)
                self.assertEqual(db.execute("SELECT COUNT(*) FROM prize_payouts").fetchone()[0],0)
        result=self.request(path,"PUT",{"status":"finished"})
        self.assertEqual(result[0],200,result)
        self.assertEqual(result[1]["settlement"]["commissionCents"],2250)
        self.assertEqual(result[1]["settlement"]["prizeCents"],12750)
        self.assertTrue(self.request(path,"PUT",{"status":"finished"})[1]["alreadySettled"])
        with app.connect_db() as db:
            self.assertEqual([app.wallet_balance_cents(db,u) for u in self.players],[7650,3825,1275])
            self.assertEqual(app.wallet_balance_cents(db,self.admin_id),2250)
            self.assertEqual({r[0] for r in db.execute("SELECT round_id FROM prize_payouts")},{rounds[-1]})
        with self.assertRaisesRegex(sqlite3.IntegrityError,"FUTSCORES_SETTLEMENT_LOCKED"):
            with app.connect_db() as db: db.execute("UPDATE matches SET home_result=9 WHERE id=?",(matches[0],))

    def test_paid_without_picks_keeps_full_prize(self):
        _, ids, _ = self.setup_pool()
        rid=ids[0]
        with app.connect_db() as db:
            uid=self.no_pick_player
            stamp=(self.now-timedelta(days=2)).isoformat()
            db.execute("INSERT INTO payments(round_id,user_id,paid,paid_at) VALUES (?,?,1,?)",(rid,uid,stamp))
            db.execute("INSERT INTO wallet_transactions(user_id,amount_cents,kind,description) VALUES (?,1000,'manual_credit','Teste')",(uid,))
            db.execute("INSERT INTO wallet_transactions(user_id,amount_cents,kind,description,reference_key) VALUES (?,-1000,'entry','Teste',?)",(uid,f"entry:round:{rid}:{uid}"))
        result=self.finish(rid)
        self.assertEqual(result[0],200,result)
        self.assertEqual(result[1]["settlement"]["grossCents"],4000)
        with app.connect_db() as db:
            self.assertEqual([app.wallet_balance_cents(db,u) for u in self.players],[2160,1080,360])
            self.assertEqual(app.wallet_balance_cents(db,self.no_pick_player),0)
            self.assertEqual(app.wallet_balance_cents(db,self.admin_id),400)

    def test_incomplete_result_and_no_funds_roll_back(self):
        _, ids, _=self.setup_pool(complete=False)
        self.assertEqual(self.finish(ids[0])[0],409)
        self.assert_unsettled(ids[0])

    def test_unfunded_legacy_flags_not_credited(self):
        _, ids, _=self.setup_pool(funded=False)
        self.assertEqual(self.finish(ids[0])[0],409)
        self.assert_unsettled(ids[0])

    def test_transaction_rollback_on_credit_failure(self):
        _, ids, _=self.setup_pool()
        with app.connect_db() as db:
            db.execute("""CREATE TRIGGER simulate_commission_failure BEFORE INSERT ON wallet_transactions
                WHEN NEW.reference_key LIKE 'commission:%' BEGIN SELECT RAISE(ABORT,'TEST_FAILURE'); END""")
        self.assertEqual(self.finish(ids[0])[0],409)
        self.assert_unsettled(ids[0])
        self.push_mock.assert_not_called()

    def test_legacy_manual_prize_is_preserved(self):
        _, ids, _ = self.setup_pool(percentages="[100]")
        rid=ids[0]
        # Represents an already archived bolão before migration.
        with app.connect_db() as db:
            db.execute("UPDATE rounds SET status='finished' WHERE id=?", (rid,))
        self.assertEqual(self.request(f"/api/admin/payouts/{rid}/{self.players[0]}","PUT",{"paid":True})[0],200)
        self.assertEqual(self.finish(rid)[0],200)
        app.init_database()
        with app.connect_db() as db:
            self.assertEqual(app.wallet_balance_cents(db,self.players[0]),2700)
            self.assertEqual(app.wallet_balance_cents(db,self.admin_id),0)
            self.assertIsNone(app.get_pool_settlement(db,round_id=rid))

    def test_missing_places_redistributed_and_no_picks_guard(self):
        _, ids, _=self.setup_pool(num=2)
        result=self.finish(ids[0])
        self.assertEqual(result[0],200,result)
        with app.connect_db() as db:
            self.assertEqual([app.wallet_balance_cents(db,u) for u in self.players[:2]],[1200,600])
            self.assertEqual(app.wallet_balance_cents(db,self.admin_id),200)
            self.assertIsNone(app.get_pool_settlement(db,round_id=1))
        self.assertEqual(self.finish(1)[0],200)
        with app.connect_db() as db:
            self.assertIsNone(app.get_pool_settlement(db,round_id=1))

    def test_no_valid_predictor_never_credits_commission(self):
        _, ids, matches = self.setup_pool(num=0)
        rid=ids[0]; uid=self.no_pick_player
        with app.connect_db() as db:
            db.execute("INSERT INTO payments(round_id,user_id,paid,paid_at) VALUES (?,?,1,?)",(rid,uid,(self.now-timedelta(days=2)).isoformat()))
            db.execute("INSERT INTO wallet_transactions(user_id,amount_cents,kind,description) VALUES (?,1000,'manual_credit','Teste')",(uid,))
            db.execute("INSERT INTO wallet_transactions(user_id,amount_cents,kind,description,reference_key) VALUES (?,-1000,'entry','Teste',?)",(uid,f"entry:round:{rid}:{uid}"))
        self.assertEqual(self.finish(rid)[0],409)
        self.assert_unsettled(rid)

    def test_proportional_ties_and_cent_remainder(self):
        standings=[{"id":1,"rank":1,"name":"A"},{"id":2,"rank":1,"name":"B"}]
        result=app.allocate_position_payouts(standings,1801,[60,30,10],redistribute_vacant=True)
        self.assertEqual([r["payoutCents"] for r in result],[901,900])

class SettlementPostgresSQLTests(unittest.TestCase):
    def test_postgres_guard_generation_and_advisory_scope(self):
        connection = Mock()
        app.install_settlement_guards(app.PostgresConnection(connection))
        statements = [call.args[0] for call in connection.execute.call_args_list]
        self.assertTrue(any("CREATE TABLE IF NOT EXISTS pool_settlements" in sql for sql in statements))
        self.assertTrue(any("pg_advisory_xact_lock" in sql and "futscores:competition:" in sql for sql in statements))
        self.assertTrue(any("CREATE TRIGGER fs_settled_matches_update" in sql for sql in statements))
        self.assertTrue(any("CREATE TRIGGER fs_settled_wallet_transactions_update" in sql for sql in statements))
        # Avoid unescaped percent placeholders in psycopg DDL.
        self.assertTrue(all("%" not in sql for sql in statements))

if __name__ == "__main__": unittest.main()
