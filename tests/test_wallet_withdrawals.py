import json
import tempfile
import threading
import unittest
from concurrent.futures import ThreadPoolExecutor
from http.server import ThreadingHTTPServer
from pathlib import Path
from urllib.error import HTTPError
from urllib.request import Request, urlopen
from uuid import uuid4

import app


class WithdrawalApiTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.original_path = app.DB_PATH
        app.DB_PATH = Path(self.temp.name) / "test.sqlite3"
        app.init_database()
        self.server = ThreadingHTTPServer(("127.0.0.1", 0), app.FutScoresHandler)
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()
        self.base = f"http://127.0.0.1:{self.server.server_port}"
        self.admin = self.login("admin@futscores.com", "admin123")
        self.player = self.login("torcedor@futscores.com", "torcida123")
        with app.connect_db() as db:
            self.user_id = db.execute(
                "SELECT id FROM users WHERE email = 'torcedor@futscores.com'"
            ).fetchone()[0]
            self.other_id = db.execute(
                "SELECT id FROM users WHERE role = 'player' AND id <> ? LIMIT 1", (self.user_id,)
            ).fetchone()[0]
            db.execute(
                "UPDATE users SET password_hash = ? WHERE id = ?",
                (app.hash_password("other1234"), self.other_id),
            )
            other_email = db.execute("SELECT email FROM users WHERE id = ?", (self.other_id,)).fetchone()[0]
            db.execute(
                "INSERT INTO wallet_transactions(user_id, amount_cents, kind, description) "
                "VALUES (?, 10000, 'manual_credit', 'Crédito de teste'), (?, 10000, 'manual_credit', 'Crédito de teste')",
                (self.user_id, self.other_id),
            )
        self.other = self.login(other_email, "other1234")

    def tearDown(self):
        self.server.shutdown()
        self.server.server_close()
        self.thread.join()
        app.DB_PATH = self.original_path
        self.temp.cleanup()

    def call(self, path, payload=None, cookie=None, method=None):
        data = json.dumps(payload).encode() if payload is not None else None
        request = Request(self.base + path, data=data, method=method or ("POST" if data else "GET"),
                          headers={"Content-Type": "application/json", **({"Cookie": cookie} if cookie else {})})
        try:
            with urlopen(request, timeout=10) as res:
                return res.status, json.load(res)
        except HTTPError as exc:
            with exc:
                return exc.code, json.load(exc)

    def login(self, email, password):
        req = Request(self.base + "/api/login", data=json.dumps({"email": email, "password": password}).encode(),
                      headers={"Content-Type": "application/json"})
        with urlopen(req, timeout=10) as res:
            return res.headers["Set-Cookie"].split(";", 1)[0]

    def payload(self, amount="60.00", **kw):
        return {"amount": amount, "pixKey": "teste@example.com", "requestKey": str(uuid4()), "confirmOwnership": True, **kw}

    def request(self, payload=None, cookie=None):
        return self.call("/api/wallet/withdrawals", payload or self.payload(), cookie or self.player)

    def review(self, withdrawal_id, action, payload=None, cookie=None):
        return self.call(f"/api/admin/wallet-withdrawals/{withdrawal_id}/{action}", payload if payload is not None else {}, cookie or self.admin)

    def wallet(self, cookie=None):
        status, data = self.call("/api/wallet", cookie=cookie or self.player)
        self.assertEqual(status, 200)
        return data

    def test_reservation_idempotency_and_approval(self):
        payload = self.payload()
        status, result = self.request(payload)
        self.assertEqual(status, 201, result)
        wid = result["withdrawalId"]
        self.assertEqual(self.wallet()["balanceCents"], 4000)
        self.assertEqual(self.wallet()["reservedCents"], 6000)
        self.assertEqual(self.request(payload)[0], 200)
        self.assertEqual(self.request(self.payload("1"))[0], 409)
        self.assertEqual(self.review(wid, "approve", {"confirmedPaid": True, "paymentReference": "E2E123456"})[0], 409)
        self.assertEqual(self.review(wid, "claim")[0], 200)
        self.assertEqual(self.review(wid, "claim")[0], 409)
        self.assertEqual(self.review(wid, "approve", {"paymentReference": "E2E123456"})[0], 400)
        self.assertEqual(self.review(wid, "approve", {"confirmedPaid": True, "paymentReference": "E2E123456"})[0], 200)
        self.assertEqual(self.review(wid, "approve", {"confirmedPaid": True, "paymentReference": "E2E123456"})[0], 409)
        wallet = self.wallet()
        self.assertEqual(wallet["balanceCents"], 4000)
        self.assertEqual(wallet["reservedCents"], 0)
        self.assertEqual(wallet["withdrawals"][0]["status"], "approved")
        self.assertEqual(wallet["withdrawals"][0]["paymentReference"], "E2E123456")
        self.assertEqual([t["amountCents"] for t in wallet["transactions"] if t["amountCents"] < 0], [-6000])
        status, latest = self.call("/api/state", cookie=self.player)
        self.assertEqual(status, 200)
        self.assertIn(f"withdrawal:{wid}:approved", [event["id"] for event in latest["walletActivity"]])
        self.assertEqual(self.request(payload)[0], 200)
        self.assertEqual(self.wallet()["balanceCents"], 4000)

    def test_reject_releases_once_and_requires_confirmation(self):
        _, result = self.request()
        wid = result["withdrawalId"]
        self.assertEqual(self.review(wid, "reject", {"note": "Chave incorreta"})[0], 400)
        self.assertEqual(self.review(wid, "reject", {"note": "Chave incorreta", "confirmedNotPaid": True})[0], 200)
        self.assertEqual(self.review(wid, "reject", {"note": "Repetição", "confirmedNotPaid": True})[0], 409)
        wallet = self.wallet()
        self.assertEqual(wallet["balanceCents"], 10000)
        self.assertEqual(wallet["reservedCents"], 0)
        self.assertEqual(wallet["withdrawals"][0]["status"], "rejected")
        self.assertEqual(wallet["withdrawals"][0]["adminNote"], "Chave incorreta")
        self.assertEqual(self.request(self.payload("100.00"))[0], 201)

    def test_auth_privacy_invalid_and_insufficient_balance(self):
        self.assertEqual(self.call("/api/wallet/withdrawals", self.payload())[0], 401)
        request = Request(self.base + "/api/wallet/withdrawals", data=json.dumps(self.payload()).encode(),
                          headers={"Content-Type": "text/plain", "Cookie": self.player})
        with self.assertRaises(HTTPError) as result:
            urlopen(request, timeout=10)
        self.assertEqual(result.exception.code, 415)
        result.exception.close()
        self.assertEqual(self.request(cookie=self.admin)[0], 403)
        for amount in ["0.99", "100.01", "NaN", "Infinity", "1.001", -5, True, "1e2"]:
            code, _ = self.request(self.payload(amount))
            self.assertEqual(code, 409 if amount == "100.01" else 400, amount)
        self.assertEqual(self.request(self.payload(confirmOwnership=False))[0], 400)
        self.assertEqual(self.request(self.payload(pixKey="\n"))[0], 400)
        _, result = self.request()
        wid = result["withdrawalId"]
        self.assertEqual(self.review(wid, "claim", cookie=self.other)[0], 403)
        self.assertEqual(self.wallet(self.other)["withdrawals"], [])
        self.assertEqual(self.wallet(self.other)["balanceCents"], 10000)
        status, admin = self.call("/api/admin", cookie=self.admin)
        self.assertEqual(status, 200)
        self.assertTrue(any(w["id"] == wid and w["pixKey"] == "teste@example.com" for w in admin["walletWithdrawals"]))
        self.assertEqual(self.call(f"/api/admin/members/{self.user_id}", cookie=self.admin, method="DELETE")[0], 409)

    def test_duplicate_payment_reference_does_not_release_or_pay_twice(self):
        _, a = self.request()
        _, b = self.request(cookie=self.other)
        for wid in (a["withdrawalId"], b["withdrawalId"]):
            self.assertEqual(self.review(wid, "claim")[0], 200)
        proof = {"confirmedPaid": True, "paymentReference": "E2E-DUPLICATE-123"}
        self.assertEqual(self.review(a["withdrawalId"], "approve", proof)[0], 200)
        self.assertEqual(self.review(b["withdrawalId"], "approve", proof)[0], 409)
        self.assertEqual(self.wallet(self.other)["withdrawals"][0]["status"], "processing")
        self.assertEqual(self.wallet(self.other)["reservedCents"], 6000)
        self.assertEqual(self.wallet(self.other)["balanceCents"], 4000)

    def test_cannot_claim_an_inconsistent_reservation(self):
        _, result = self.request()
        wid = result["withdrawalId"]
        with app.connect_db() as db:
            db.execute("DELETE FROM wallet_transactions WHERE reference_key = ?", (f"withdrawal:{wid}",))
        self.assertEqual(self.review(wid, "claim")[0], 409)
        self.assertEqual(self.wallet()["withdrawals"][0]["status"], "pending")

    def test_only_claiming_admin_can_finalize_and_prize_reversal_is_guarded(self):
        with app.connect_db() as db:
            db.execute("INSERT INTO users(name,email,password_hash,team,role) VALUES ('Second admin','second@futscores.local',?,'Brasil','admin')", (app.hash_password("second123"),))
            db.execute("INSERT INTO wallet_transactions(user_id,amount_cents,kind,description,reference_key) VALUES (?, 5000, 'prize', 'Prêmio teste', ?)", (self.user_id, f"prize:1:{self.user_id}"))
            db.execute("INSERT INTO prize_payouts(round_id,user_id,amount_cents,paid_at) VALUES (1,?,5000,?)", (self.user_id, "2026-01-01T00:00:00+00:00"))
        second = self.login("second@futscores.local", "second123")
        _, result = self.request(self.payload("120.00"))
        wid = result["withdrawalId"]
        self.assertEqual(self.review(wid,"claim")[0],200)
        self.assertEqual(self.review(wid,"approve",{"confirmedPaid":True,"paymentReference":"E2E-TESTE-123"},cookie=second)[0],409)
        self.assertEqual(self.call(f"/api/admin/payouts/1/{self.user_id}", {"paid":False}, self.admin, "PUT")[0],409)
        self.assertEqual(self.wallet()["balanceCents"],3000)
        self.assertEqual(self.review(wid,"reject",{"note":"Não pago","confirmedNotPaid":True})[0],200)
        self.assertEqual(self.call(f"/api/admin/payouts/1/{self.user_id}", {"paid":False}, self.admin, "PUT")[0],200)
        self.assertEqual(self.wallet()["balanceCents"],10000)

    def test_concurrent_requests_and_entry_debit_cannot_overspend(self):
        barrier = threading.Barrier(3)
        def withdraw():
            barrier.wait()
            return self.request(self.payload("80"))[0]
        def entry():
            barrier.wait()
            with app.connect_db() as db:
                return app.debit_wallet_for_entry(db, self.user_id, 8000, "test-concurrent-entry", "Inscrição", None)
        with ThreadPoolExecutor(max_workers=3) as executor:
            a = executor.submit(withdraw)
            b = executor.submit(withdraw)
            c = executor.submit(entry)
            outcomes = [a.result(), b.result()]
            entry_paid = c.result()
        self.assertEqual(outcomes.count(201) + int(entry_paid), 1)
        self.assertEqual(self.wallet()["balanceCents"], 2000)


if __name__ == "__main__":
    unittest.main()
