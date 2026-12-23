"""Institutional content, new member declaration and shared data privacy."""
import hashlib
import json
import re
import tempfile
import threading
import unittest
from datetime import datetime, timedelta, timezone
from html.parser import HTMLParser
from http.server import ThreadingHTTPServer
from pathlib import Path
from unittest.mock import patch
from urllib.error import HTTPError
from urllib.request import Request, urlopen

import app


class DocumentParser(HTMLParser):
    def __init__(self):
        super().__init__()
        self.ids = set()
        self.anchors = []
        self.inline_script = False

    def handle_starttag(self, tag, attrs):
        attrs = dict(attrs)
        if "id" in attrs:
            self.ids.add(attrs["id"])
        if tag == "a" and attrs.get("href", "").startswith("#"):
            self.anchors.append(attrs["href"][1:])
        if tag == "script" and not attrs.get("src"):
            self.inline_script = True


class InstitutionalTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.temp = tempfile.TemporaryDirectory()
        cls.db_patch = patch.multiple(app, DB_PATH=Path(cls.temp.name) / "institutional.sqlite3", DATABASE_URL="")
        cls.db_patch.start()
        app.init_database()
        cls.server = ThreadingHTTPServer(("127.0.0.1", 0), app.FutScoresHandler)
        cls.thread = threading.Thread(target=cls.server.serve_forever, daemon=True)
        cls.thread.start()
        cls.url = f"http://127.0.0.1:{cls.server.server_port}"

    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown()
        cls.server.server_close()
        cls.thread.join()
        cls.db_patch.stop()
        cls.temp.cleanup()

    def request(self, path, payload=None, cookie=None):
        req = Request(
            self.url + path,
            data=json.dumps(payload).encode() if payload is not None else None,
            headers={"Content-Type": "application/json", **({"Cookie": cookie} if cookie else {})},
        )
        try:
            response = urlopen(req)
        except HTTPError as error:
            response = error
        with response:
            content = response.read().decode()
            if response.headers.get("Content-Type", "").startswith("application/json"):
                content = json.loads(content)
            return response.status, content, response.headers

    def test_public_document_has_all_sections_and_working_anchors(self):
        with patch.dict("os.environ", {"FUTSCORES_LEGAL_OPERATOR": "", "FUTSCORES_LEGAL_REVIEWED": "0"}):
            status, content, headers = self.request("/institucional")
        self.assertEqual(status, 200)
        self.assertIn("text/html", headers["Content-Type"])
        self.assertIn("no-store", headers["Cache-Control"])
        self.assertNotIn("{{OPERATOR}}", content)
        self.assertIn("Versão para revisão", content)
        self.assertIn("bolaofutscores@gmail.com", content)
        document = DocumentParser()
        document.feed(content)
        self.assertTrue({"sobre", "regras", "termos", "privacidade", "cookies", "responsavel", "contato"} <= document.ids)
        self.assertTrue(set(document.anchors) <= document.ids)
        self.assertFalse(document.inline_script)

    def test_operator_is_escaped_and_review_notice_requires_confirmation(self):
        malicious = '<img src=x onerror=alert(1)>'
        with patch.dict("os.environ", {"FUTSCORES_LEGAL_OPERATOR": malicious, "FUTSCORES_LEGAL_REVIEWED": "1"}):
            status, content, _ = self.request("/institucional")
        self.assertEqual(status, 200)
        self.assertNotIn(malicious, content)
        self.assertIn("&lt;img", content)
        self.assertNotIn("Versão para revisão.", content)
        with patch.dict("os.environ", {"FUTSCORES_LEGAL_OPERATOR": "Responsável de Teste", "FUTSCORES_LEGAL_REVIEWED": "0"}):
            self.assertIn("Versão para revisão", self.request("/institucional")[1])

    def test_registration_requires_boolean_adult_declaration_and_persists_record(self):
        payload = {"name": "Pessoa de teste", "email": "adulto@example.test", "password": "testeSenha123", "team": "Palmeiras"}
        for declaration in (None, False, "true", 1):
            sample = dict(payload)
            if declaration is not None:
                sample["adultConfirmed"] = declaration
            status, response, _ = self.request("/api/register", sample)
            self.assertEqual(status, 400)
            self.assertIn("18 anos", response["error"])
        with app.connect_db() as db:
            self.assertIsNone(db.execute("SELECT id FROM users WHERE email=?", (payload["email"],)).fetchone())
        status, response, _ = self.request("/api/register", {
            **payload, "adultConfirmed": True, "termsAccepted": True,
            "privacyAcknowledged": True, "policyVersion": app.current_policy_document()[1],
        })
        self.assertEqual(status, 200)
        user_id = response["user"]["id"]
        with app.connect_db() as db:
            declaration = db.execute("SELECT * FROM registration_declarations WHERE user_id=?", (user_id,)).fetchone()
            self.assertEqual(declaration["minimum_age"], 18)
            self.assertEqual(declaration["declaration_version"], app.AGE_DECLARATION_VERSION)
            self.assertIsNotNone(datetime.fromisoformat(declaration["declared_at"]).tzinfo)
        # Migration is additive and repeated initialization preserves the evidence.
        app.init_database()
        with app.connect_db() as db:
            self.assertEqual(db.execute("SELECT COUNT(*) FROM registration_declarations WHERE user_id=?", (user_id,)).fetchone()[0], 1)
        # Existing accounts continue to log in; no declaration is invented for them.
        self.assertEqual(self.request("/api/login", {"email":"torcedor@futscores.com","password":"torcida123"})[0], 200)

    def test_policy_acceptance_requires_explicit_booleans_and_current_version(self):
        payload = {"name": "Aceite teste", "email": "aceite@example.test", "password": "testeSenha123", "team": "Palmeiras", "adultConfirmed": True}
        with patch.dict("os.environ", {"FUTSCORES_LEGAL_OPERATOR": "Responsável teste", "FUTSCORES_LEGAL_REVIEWED": "0"}):
            status, home, headers = self.request("/")
            self.assertEqual(status, 200)
            self.assertIn("no-store", headers["Cache-Control"])
            version = re.search(r'<meta name="futscores-policy-version" content="([a-f0-9]{64})">', home).group(1)
            self.assertIn('name="futscores-policy-reviewed" content="0"', home)
            status, document, headers = self.request("/institucional")
            self.assertEqual(status, 200)
            self.assertEqual(headers["X-Futscores-Policy-Version"], version)
            self.assertEqual(hashlib.sha256(document.encode()).hexdigest(), version)
            valid = {**payload, "termsAccepted": True, "privacyAcknowledged": True, "policyVersion": version}
            for field in ("termsAccepted", "privacyAcknowledged"):
                for invalid in (None, False, "true", 1):
                    request = dict(valid)
                    if invalid is None:
                        request.pop(field)
                    else:
                        request[field] = invalid
                    self.assertEqual(self.request("/api/register", request)[0], 400)
            for wrong in ("", "0"*64, None):
                self.assertEqual(self.request("/api/register", {**valid, "policyVersion": wrong})[0], 409)
            with app.connect_db() as db:
                self.assertIsNone(db.execute("SELECT id FROM users WHERE email=?", (payload["email"],)).fetchone())
            status, response, _ = self.request("/api/register", valid)
            self.assertEqual(status, 200)
            uid = response["user"]["id"]
            self.assertEqual(self.request("/api/register", valid)[0], 409)
            with app.connect_db() as db:
                accepted = db.execute("SELECT * FROM registration_policy_acceptances WHERE user_id=?", (uid,)).fetchone()
                snapshot = db.execute("SELECT * FROM legal_document_versions WHERE version=?", (version,)).fetchone()
                self.assertEqual(accepted["document_version"], version)
                self.assertEqual(accepted["terms_accepted"], 1)
                self.assertEqual(accepted["privacy_acknowledged"], 1)
                self.assertIsNotNone(datetime.fromisoformat(accepted["accepted_at"]).tzinfo)
                self.assertEqual(snapshot["document_html"], document)
                self.assertEqual(snapshot["reviewed"], 0)
                self.assertEqual(db.execute("SELECT COUNT(*) FROM registration_policy_acceptances WHERE user_id=?", (uid,)).fetchone()[0], 1)
        with patch.dict("os.environ", {"FUTSCORES_LEGAL_OPERATOR": "Responsável teste", "FUTSCORES_LEGAL_REVIEWED": "1"}):
            updated = app.current_policy_document()[1]
            self.assertNotEqual(updated, version)
            self.assertEqual(self.request("/api/register", {**valid, "email": "outro@example.test"})[0], 409)
            status, response, _ = self.request("/api/register", {
                **valid, "email": "outro@example.test", "policyVersion": updated,
            })
            self.assertEqual(status, 200)
        app.init_database()
        with app.connect_db() as db:
            self.assertEqual(db.execute("SELECT reviewed FROM legal_document_versions WHERE version=?", (version,)).fetchone()[0], 0)
            self.assertEqual(db.execute("SELECT reviewed FROM legal_document_versions WHERE version=?", (updated,)).fetchone()[0], 1)
            self.assertEqual(db.execute("SELECT document_version FROM registration_policy_acceptances WHERE user_id=?", (uid,)).fetchone()[0], version)
            existing = db.execute("SELECT id FROM users WHERE email='torcedor@futscores.com'").fetchone()[0]
            self.assertIsNone(db.execute("SELECT 1 FROM registration_policy_acceptances WHERE user_id=?", (existing,)).fetchone())
        self.assertEqual(self.request("/api/login", {"email": "torcedor@futscores.com", "password": "torcida123"})[0], 200)

    def test_missing_document_does_not_prevent_existing_login(self):
        with patch("app.current_policy_document", side_effect=OSError("test document missing")):
            status, home, _ = self.request("/")
            self.assertEqual(status, 200)
            self.assertIn('name="futscores-policy-version" content=""', home)
            payload = {"name": "Teste", "email": "missing@example.test", "password": "testeSenha123",
                       "team": "Palmeiras", "adultConfirmed": True, "termsAccepted": True,
                       "privacyAcknowledged": True, "policyVersion": "0"*64}
            self.assertEqual(self.request("/api/register", payload)[0], 503)
            self.assertEqual(self.request("/api/login", {"email":"torcedor@futscores.com","password":"torcida123"})[0], 200)

    def test_shared_standings_do_not_include_contact_details(self):
        now = datetime.now(timezone.utc)
        with app.connect_db() as db:
            other = db.execute("SELECT id FROM users WHERE role='player' AND email<>'torcedor@futscores.com' LIMIT 1").fetchone()[0]
            rid = db.execute("INSERT INTO rounds(name,date_range,status,prize_cents) VALUES ('Privacidade','Teste','active',1000) RETURNING id").fetchone()[0]
            mid = db.execute("INSERT INTO matches(round_id,starts_at,home_team,away_team) VALUES (?,?,?,?) RETURNING id",
                             (rid,(now+timedelta(days=1)).isoformat(),"Palmeiras","Santos")).fetchone()[0]
            db.execute("INSERT INTO payments(round_id,user_id,paid,paid_at) VALUES (?,?,1,?)",(rid,other,now.isoformat()))
            db.execute("INSERT INTO picks(user_id,match_id,home_score,away_score) VALUES (?,?,1,0)",(other,mid))
            standings = app.make_round_standings(db, rid)
            self.assertEqual(standings[0]["id"], other)
            self.assertFalse({"email","phone","pixKey","role"} & set(standings[0]))
        status, content, _ = self.request(f"/api/public/boloes/weekly/{rid}")
        self.assertEqual(status, 200)
        self.assertTrue(content["standings"])
        self.assertNotIn("email", content["standings"][0])


if __name__ == "__main__":
    unittest.main()
