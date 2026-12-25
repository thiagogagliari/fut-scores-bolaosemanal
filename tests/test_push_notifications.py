import base64
import json
import os
import tempfile
import threading
import time
import unittest
from datetime import datetime, timedelta, timezone
from http.server import ThreadingHTTPServer
from pathlib import Path
from unittest.mock import patch
from urllib.error import HTTPError
from urllib.request import Request, urlopen
from uuid import uuid4

from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.hazmat.primitives.serialization import Encoding, PublicFormat
import app

def encode(value):
    return base64.urlsafe_b64encode(value).decode().rstrip("=")

def keys():
    key = ec.generate_private_key(ec.SECP256R1())
    return encode(key.public_key().public_bytes(Encoding.X962,PublicFormat.UncompressedPoint)), encode(key.private_numbers().private_value.to_bytes(32,"big"))

def subscription(name):
    return {"endpoint":"https://fcm.googleapis.com/fcm/send/"+name,"keys":{"p256dh":keys()[0],"auth":encode(os.urandom(16))}}

class PushTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp=tempfile.TemporaryDirectory()
        cls.settings=patch.multiple(app,DATABASE_URL="",DB_PATH=Path(cls.tmp.name)/"db.sqlite")
        cls.settings.start()
        pub,priv=keys()
        cls.env=patch.dict(os.environ,{"FUTSCORES_VAPID_PUBLIC_KEY":pub,"FUTSCORES_VAPID_PRIVATE_KEY":priv,"FUTSCORES_VAPID_SUBJECT":"mailto:admin@example.test"})
        cls.env.start()
        app.init_database()
        cls.server=ThreadingHTTPServer(("127.0.0.1",0),app.FutScoresHandler)
        cls.thread=threading.Thread(target=cls.server.serve_forever,daemon=True)
        cls.thread.start()
        cls.base=f"http://127.0.0.1:{cls.server.server_port}"
        with app.connect_db() as db:
            cls.player_id=db.execute("SELECT id FROM users WHERE email='torcedor@futscores.com'").fetchone()[0]
            cls.admin_id=db.execute("SELECT id FROM users WHERE role='admin'").fetchone()[0]
            cls.other_id=db.execute("SELECT id FROM users WHERE role='player' AND id<>? LIMIT 1",(cls.player_id,)).fetchone()[0]
    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown(); cls.server.server_close(); cls.thread.join()
        cls.env.stop(); cls.settings.stop(); cls.tmp.cleanup()
    def setUp(self):
        self.delivery=patch.object(app,"push_delivery",return_value=201)
        self.transport=self.delivery.start(); self.addCleanup(self.delivery.stop)
        self.cookies={}
        with app.connect_db() as db:
            db.execute("DELETE FROM sessions")
            db.execute("DELETE FROM auth_rate_limits")
            db.execute("DELETE FROM support_messages")
            db.execute("DELETE FROM support_conversations")
            for name,uid in [("player",self.player_id),("admin",self.admin_id),("other",self.other_id)]:
                token=uuid4().hex
                db.execute("INSERT INTO sessions(token,user_id,expires_at) VALUES (?,?,?)",(token,uid,int(time.time())+3600))
                self.cookies[name]="futscores_session="+token
        self.player=subscription("player"); self.admin=subscription("admin")
    def call(self, action, body, who=None, path="/api/push/", headers=None, method="POST"):
        req=Request(self.base+path+action,data=json.dumps(body).encode(),method=method,
                    headers={"Content-Type":"application/json",**({"Cookie":self.cookies[who]} if who else {}),**(headers or {})})
        try: res=urlopen(req,timeout=10)
        except HTTPError as exc: res=exc
        with res: return res.status,json.load(res)
    def activate(self):
        self.assertEqual(self.call("subscribe",self.player,"player")[0],200)
        self.assertEqual(self.call("subscribe",self.admin,"admin")[0],200)
    def test_optin_and_role_isolation(self):
        self.assertEqual(self.call("subscribe",self.player)[0],401)
        off=self.call("status",{"endpoint":self.player["endpoint"]},"player")[1]
        self.assertTrue(off["configured"]); self.assertFalse(off["enabled"])
        self.activate()
        self.assertTrue(self.call("status",{"endpoint":self.player["endpoint"]},"player")[1]["enabled"])
        self.assertFalse(self.call("status",{"endpoint":self.player["endpoint"]},"other")[1]["enabled"])
        self.assertTrue(app.send_push("admin_deposit"))
        self.assertEqual(self.transport.call_args.args[0]["endpoint"],self.admin["endpoint"])
        self.assertTrue(app.send_push("player_support",self.player_id))
        self.assertEqual(self.transport.call_args.args[0]["endpoint"],self.player["endpoint"])
        self.assertFalse(app.send_push("player_support",self.other_id))
        self.assertEqual(self.call("test",{"endpoint":self.player["endpoint"]},"other")[0],503)
        self.assertEqual(self.call("test",{"endpoint":self.player["endpoint"]},"player")[0],200)
        self.assertEqual(self.call("unsubscribe",{},"player")[0],200)
        self.assertFalse(app.send_push("player_support",self.player_id))
    def test_invalid_endpoints_and_csrf(self):
        for endpoint in ["http://fcm.googleapis.com/send/1","https://127.0.0.1/test","https://fcm.googleapis.com.attacker.test/x","https://fcm.googleapis.com@attacker.test/x","https://fcm.googleapis.com:444/x","https://fcm.googleapis.com/abc#fragment"]:
            self.assertEqual(self.call("subscribe",{**self.player,"endpoint":endpoint},"player")[0],400)
        self.assertEqual(self.call("subscribe",self.player,"player",headers={"Origin":"https://evil.test"})[0],403)
        self.assertEqual(self.call("subscribe",self.player,"player")[0],200)
        forged=subscription("player")
        self.assertEqual(self.call("subscribe",forged,"other")[0],409)
        self.assertEqual(self.call("subscribe",{"endpoint":self.player["endpoint"],"keys":{"p256dh":"bad","auth":"bad"}},"player")[0],400)
    def test_expiration_logout_and_gone_provider(self):
        self.activate()
        with app.connect_db() as db:
            db.execute("UPDATE sessions SET expires_at=0 WHERE user_id=?",(self.player_id,))
        self.assertFalse(app.send_push("player_support",self.player_id))
        self.transport.return_value=410
        self.assertFalse(app.send_push("admin_support"))
        with app.connect_db() as db:
            self.assertFalse(db.execute("SELECT 1 FROM push_subscriptions WHERE endpoint=?",(self.admin["endpoint"],)).fetchone())
        self.assertEqual(self.call("subscribe",self.admin,"admin")[0],200)
        self.assertEqual(self.call("logout",{},"admin",path="/api/")[0],200)
        with app.connect_db() as db:
            self.assertFalse(db.execute("SELECT 1 FROM push_subscriptions WHERE endpoint=?",(self.admin["endpoint"],)).fetchone())
    def test_support_after_commit_and_no_retry_duplicate(self):
        self.activate()
        with patch.object(app,"support_clock",return_value=datetime(2026,12,25,15,tzinfo=timezone.utc)):
            body={"topic":"Depósitos e saques","message":"Informação privada","requestKey":str(uuid4())}
            self.assertEqual(self.call("messages",body,"player",path="/api/support/")[0],200)
            self.assertEqual(self.transport.call_args.args[2],"admin_support")
            self.assertEqual(self.call("messages",body,"player",path="/api/support/")[0],200)
            self.assertEqual(self.transport.call_count,1)
            body["requestKey"]=str(uuid4())
            self.assertEqual(self.call("conversation/"+str(self.player_id),body,"admin",path="/api/support/")[0],200)
            self.assertEqual(self.transport.call_args.args[2],"player_support")
            self.assertEqual(self.transport.call_args.args[0]["endpoint"],self.player["endpoint"])
            self.assertEqual(self.transport.call_count,2)
    def test_config_disabled_preserves_routes(self):
        with patch.dict(os.environ,{"FUTSCORES_VAPID_PRIVATE_KEY":""}):
            self.assertFalse(self.call("status",{},"player")[1]["configured"])
            self.assertEqual(self.call("subscribe",self.player,"player")[0],503)
            self.assertFalse(app.send_push("admin_support"))
            self.transport.assert_not_called()
    def test_wallet_and_enrollment_events_only_on_committed_changes(self):
        self.activate()
        start=(datetime.now(timezone.utc)+timedelta(days=2)).isoformat()
        with app.connect_db() as db:
            db.execute("INSERT INTO wallet_transactions(user_id,amount_cents,kind,description) VALUES (?,5000,'manual_credit','Teste push')",(self.player_id,))
            db.execute("INSERT INTO app_settings(key,value) VALUES ('pix_payment_key','teste@example.test') ON CONFLICT(key) DO UPDATE SET value=excluded.value")
            rid=db.execute("INSERT INTO rounds(name,date_range,status,prize_cents) VALUES ('Push semanal','2027','active',1000) RETURNING id").fetchone()[0]
            mid=db.execute("INSERT INTO matches(round_id,starts_at,home_team,away_team) VALUES (?,?,?,?) RETURNING id",(rid,start,"Ceará","Fortaleza")).fetchone()[0]
            cid=db.execute("INSERT INTO competitions(name,season,round_count,status,prize_pool_cents,entry_fee_cents) VALUES ('Push temporada','2027',38,'active',0,1000) RETURNING id").fetchone()[0]
        # New first weekly pick triggers one admin alert; revisions do not.
        pick={"roundId":rid,"picks":[{"matchId":mid,"home":1,"away":0}]}
        self.assertEqual(self.call("picks",pick,"player",path="/api/",method="PUT")[0],200)
        self.assertEqual(self.transport.call_args.args[2],"admin_weekly")
        pick["picks"][0]["home"]=2
        self.assertEqual(self.call("picks",pick,"player",path="/api/",method="PUT")[0],200)
        self.assertEqual(self.transport.call_count,1)
        self.assertEqual(self.call(f"payments/{rid}/{self.player_id}",{"paid":True},"admin",path="/api/admin/",method="PUT")[0],200)
        self.assertEqual(self.transport.call_args.args[2],"player_entry")
        # Deposit retry and approved credit remain idempotent.
        deposit={"amount":"10.00","paymentReference":"PUSH12345678"}
        st,data=self.call("wallet/deposits",deposit,"player",path="/api/")
        self.assertEqual(st,201); self.assertEqual(self.transport.call_args.args[2],"admin_deposit")
        self.assertEqual(self.call("wallet/deposits",deposit,"player",path="/api/")[0],200)
        self.assertEqual(self.transport.call_count,3)
        self.assertEqual(self.call(f"wallet-deposits/{data['depositId']}/approve",{"paymentReference":"PUSH12345678","confirmedReceived":True},"admin",path="/api/admin/")[0],200)
        self.assertEqual(self.transport.call_args.args[2],"player_wallet")
        # Failure of the provider never rolls back a valid withdrawal.
        self.transport.return_value=503
        withdraw={"amount":"10.00","pixKey":"teste@example.test","requestKey":str(uuid4()),"confirmOwnership":True}
        st,result=self.call("wallet/withdrawals",withdraw,"player",path="/api/")
        self.assertEqual(st,201); self.assertEqual(self.transport.call_args.args[2],"admin_withdrawal")
        self.assertEqual(self.call("wallet/withdrawals",withdraw,"player",path="/api/")[0],200)
        self.assertEqual(self.transport.call_count,6)
        self.transport.return_value=201
        self.assertEqual(self.call(f"competitions/{cid}/participation",{},"player",path="/api/")[0],200)
        self.assertEqual(self.transport.call_args.args[2],"admin_season")
        self.assertEqual(self.call(f"competitions/{cid}/participation",{},"player",path="/api/")[0],200)
        self.assertEqual(self.transport.call_count,7)
    def test_admin_deposit_retries_transient_failure_only_for_admin(self):
        self.activate()
        with app.connect_db() as db:
            db.execute("INSERT INTO app_settings(key,value) VALUES ('pix_payment_key','teste@example.test') ON CONFLICT(key) DO UPDATE SET value=excluded.value")
        # The request is committed; transient provider failure does not lose the alert.
        self.transport.side_effect=[503,201]
        deposit={"amount":"10.00","paymentReference":"PUSHRETRY"+uuid4().hex[:12]}
        with patch("builtins.print") as log:
            code,result=self.call("wallet/deposits",deposit,"player",path="/api/")
        self.assertEqual(code,201)
        self.assertEqual(self.transport.call_count,2)
        first,second=[call.args for call in self.transport.call_args_list]
        self.assertEqual(first[0]["endpoint"],self.admin["endpoint"])
        self.assertEqual(second[0]["endpoint"],self.admin["endpoint"])
        self.assertEqual(first[2:],second[2:])
        self.assertEqual(first[2],"admin_deposit")
        self.assertTrue(any("accepted=1/1" in str(call) and "[503,201]" in str(call) for call in log.call_args_list))
        self.assertEqual(self.call("wallet/deposits",deposit,"player",path="/api/")[0],200)
        self.assertEqual(self.transport.call_count,2)
        self.transport.side_effect=None; self.transport.return_value=403
        self.assertFalse(app.send_push("admin_deposit"))
        self.assertEqual(self.transport.call_count,3)  # Permanent error: no retry.
        self.transport.return_value=429
        self.assertFalse(app.send_push("admin_deposit"))
        self.assertEqual(self.transport.call_count,4)  # Respect provider rate limit.

    def test_actual_pywebpush_encrypts_and_blocks_redirects(self):
        import requests
        with patch("requests.Session.send") as send:
            resp=requests.Response(); resp.status_code=201; resp._content=b""
            send.return_value=resp
            row={"endpoint":self.player["endpoint"],**self.player["keys"]}
            # bypass only the fake provider while exercising the real library
            self.delivery.stop()
            try:
                self.assertEqual(app.push_delivery(row,app.push_config(),"player_support"),201)
                req=send.call_args.args[0]
                self.assertEqual(req.headers["Content-Encoding"],"aes128gcm")
                self.assertIn("vapid",req.headers["Authorization"].lower())
                self.assertEqual(req.headers["Urgency"],"high")
                self.assertEqual(req.headers["TTL"],"900")
                self.assertRegex(req.headers["Topic"],r"^[A-Za-z0-9_-]{16}$")
                self.assertNotIn(b"player_support",req.body)
                self.assertFalse(send.call_args.kwargs["allow_redirects"])
            finally: self.delivery.start()

if __name__=="__main__":
    unittest.main()
