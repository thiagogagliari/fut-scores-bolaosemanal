import base64
import json
import re
import sqlite3
import tempfile
import threading
import unittest
from datetime import datetime, timedelta, timezone
from http.server import ThreadingHTTPServer
from pathlib import Path
from urllib.error import HTTPError
from urllib.request import Request, urlopen
from unittest.mock import patch

import app


class AdminApiTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.temp_dir = tempfile.TemporaryDirectory()
        cls.original_db_path = app.DB_PATH
        app.DB_PATH = Path(cls.temp_dir.name) / "test.sqlite3"
        app.init_database()
        cls.server = ThreadingHTTPServer(("127.0.0.1", 0), app.FutScoresHandler)
        cls.server_thread = threading.Thread(target=cls.server.serve_forever, daemon=True)
        cls.server_thread.start()
        cls.base_url = f"http://127.0.0.1:{cls.server.server_port}"
        cls.admin_cookie = cls.login("admin@futscores.com", "admin123")
        cls.player_cookie = cls.login("torcedor@futscores.com", "torcida123")
        seeded_player_id = cls.request_json("/api/state", cookie=cls.player_cookie)[1]["user"]["id"]
        cls.credit_test_wallet(seeded_player_id)

    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown()
        cls.server.server_close()
        cls.server_thread.join()
        app.DB_PATH = cls.original_db_path
        cls.temp_dir.cleanup()

    @classmethod
    def request_json(cls, path, method="GET", payload=None, cookie=None):
        data = json.dumps(payload).encode("utf-8") if payload is not None else None
        request = Request(
            cls.base_url + path,
            data=data,
            method=method,
            headers={
                "Content-Type": "application/json",
                **({"Cookie": cookie} if cookie else {}),
            },
        )
        try:
            with urlopen(request) as response:
                status, payload = response.status, json.loads(response.read())
        except HTTPError as error:
            try:
                status, payload = error.code, json.loads(error.read())
            finally:
                error.close()
        if path == "/api/register" and status == 200:
            cls.credit_test_wallet(payload["user"]["id"])
        return status, payload

    @classmethod
    def credit_test_wallet(cls, user_id, amount_cents=1_000_000):
        with app.connect_db() as db:
            db.execute(
                "INSERT INTO wallet_transactions(user_id, amount_cents, kind, description, reference_key) "
                "VALUES (?, ?, 'manual_credit', 'Crédito de teste', ?) ON CONFLICT DO NOTHING",
                (user_id, amount_cents, f"test-fixture:auto-credit:{user_id}"),
            )

    def advance_fixture(self, round_id, match_ids=None, kickoff=None):
        # Only test setup: simulate elapsed calendar time after predictions and payment.
        kickoff = kickoff or datetime.now(timezone.utc) - timedelta(minutes=5)
        with app.connect_db() as db:
            round_row = db.execute("SELECT competition_id FROM rounds WHERE id=?", (round_id,)).fetchone()
            if match_ids is None:
                match_ids = [row["id"] for row in db.execute("SELECT id FROM matches WHERE round_id=?", (round_id,))]
            for match_id in match_ids:
                db.execute("UPDATE matches SET starts_at=? WHERE id=?", (kickoff.isoformat(), match_id))
            paid_at=(kickoff-timedelta(days=2)).isoformat()
            if round_row["competition_id"] is None:
                db.execute("UPDATE payments SET paid_at=? WHERE round_id=? AND paid=1",(paid_at,round_id))
            else:
                db.execute("UPDATE competition_participants SET paid_at=? WHERE competition_id=? AND paid=1 AND (paid_at IS NULL OR julianday(paid_at)>=julianday(?))",(paid_at,round_row["competition_id"],kickoff.isoformat()))
        return kickoff.isoformat()

    @classmethod
    def login(cls, email, password):
        request = Request(
            cls.base_url + "/api/login",
            data=json.dumps({"email": email, "password": password}).encode("utf-8"),
            headers={"Content-Type": "application/json"},
        )
        with urlopen(request) as response:
            json.loads(response.read())
            return response.headers["Set-Cookie"].split(";", 1)[0]

    def test_position_payout_distribution_shares_tied_places(self):
        standings = [
            {"id": 1, "name": "Alice", "rank": 1},
            {"id": 2, "name": "Bruno", "rank": 1},
            {"id": 3, "name": "Carla", "rank": 3},
        ]
        result = app.allocate_position_payouts(standings, 10_000, [60, 30, 10])
        self.assertEqual(
            {entry["id"]: entry["payoutCents"] for entry in result},
            {1: 4_500, 2: 4_500, 3: 1_000},
        )

    def test_admin_login_and_player_access_are_role_protected(self):
        status, payload = self.request_json("/api/state", cookie=self.admin_cookie)
        self.assertEqual(status, 200)
        self.assertEqual(payload["user"]["role"], "admin")

        status, payload = self.request_json("/api/admin", cookie=self.player_cookie)
        self.assertEqual(status, 403)
        self.assertIn("administradores", payload["error"])

    def test_boost_selection_locks_only_when_the_chosen_match_starts(self):
        with app.connect_db() as db:
            previous_statuses = {
                row["id"]: row["status"]
                for row in db.execute("SELECT id, status FROM rounds")
            }
            tournament = db.execute(
                "SELECT id FROM tournaments ORDER BY id LIMIT 1"
            ).fetchone()
        round_id = None
        try:
            status, created_round = self.request_json(
                "/api/admin/rounds",
                "POST",
                {"name": "Trava do bônus", "dateRange": "Teste", "prizeCents": 500},
                self.admin_cookie,
            )
            self.assertEqual(status, 201)
            round_id = created_round["id"]
            first_kickoff = datetime.now(timezone.utc) - timedelta(minutes=5)
            kickoff = datetime.now(timezone.utc) + timedelta(days=2)
            payload = {
                "home": "Palmeiras",
                "away": "Santos",
                "startsAt": kickoff.isoformat(),
                "isFinal": True,
            }
            if tournament:
                payload["tournamentId"] = tournament["id"]
            status, created_match = self.request_json(
                f"/api/admin/rounds/{round_id}/matches",
                "POST",
                payload,
                self.admin_cookie,
            )
            self.assertEqual(status, 201)

            earlier_match = dict(payload)
            earlier_match.update(
                {
                    "home": "Flamengo",
                    "away": "Ceará",
                    "startsAt": first_kickoff.isoformat(),
                    "isFinal": False,
                }
            )
            status, earlier = self.request_json(
                f"/api/admin/rounds/{round_id}/matches",
                "POST",
                earlier_match,
                self.admin_cookie,
            )
            self.assertEqual(status, 201)
            with app.connect_db() as db:
                player_id = db.execute(
                    "SELECT id FROM users WHERE email = ?",
                    ("torcedor@futscores.com",),
                ).fetchone()["id"]
                db.execute(
                    """
                    INSERT INTO payments(round_id, user_id, paid, paid_at)
                    VALUES (?, ?, TRUE, ?)
                    """,
                    (
                        round_id,
                        player_id,
                        (first_kickoff - timedelta(days=1)).isoformat(),
                    ),
                )

            _, state = self.request_json("/api/state", cookie=self.player_cookie)
            self.assertEqual(state["round"]["scoringVersion"], app.CURRENT_SCORING_VERSION)
            self.assertEqual(state["round"]["finalMatchId"], created_match["id"])
            self.assertTrue(
                next(
                    match
                    for match in state["round"]["matches"]
                    if match["id"] == created_match["id"]
                )["isFinal"]
            )
            self.assertTrue(state["round"]["eligible"])

            duplicate = dict(payload)
            duplicate["home"] = "Flamengo"
            duplicate["away"] = "Ceará"
            duplicate["startsAt"] = (kickoff + timedelta(hours=1)).isoformat()
            status, error = self.request_json(
                f"/api/admin/rounds/{round_id}/matches",
                "POST",
                duplicate,
                self.admin_cookie,
            )
            self.assertEqual(status, 409)
            self.assertIn("partida final", error["error"].lower())

            status, selected = self.request_json(
                "/api/boost",
                "PUT",
                {"matchId": created_match["id"]},
                self.player_cookie,
            )
            self.assertEqual(status, 200)
            self.assertEqual(selected["boostMatchId"], created_match["id"])
            _, state = self.request_json("/api/state", cookie=self.player_cookie)
            self.assertEqual(state["round"]["boostMatchId"], created_match["id"])
            self.assertFalse(state["round"]["boostLocked"])
            selected_match = next(
                match
                for match in state["round"]["matches"]
                if match["id"] == created_match["id"]
            )
            self.assertEqual(selected_match["boostedUserIds"], [])
            status, cleared = self.request_json(
                "/api/boost",
                "PUT",
                {"matchId": None},
                self.player_cookie,
            )
            self.assertEqual(status, 200)
            self.assertIsNone(cleared["boostMatchId"])

            status, selected = self.request_json(
                "/api/boost",
                "PUT",
                {"matchId": created_match["id"]},
                self.player_cookie,
            )
            self.assertEqual(status, 200)
            self.assertEqual(selected["boostMatchId"], created_match["id"])
            with app.connect_db() as db:
                db.execute(
                    "UPDATE matches SET starts_at = ? WHERE id = ?",
                    (
                        (datetime.now(timezone.utc) - timedelta(minutes=1)).isoformat(),
                        created_match["id"],
                    ),
                )
            _, state = self.request_json("/api/state", cookie=self.player_cookie)
            self.assertTrue(state["round"]["boostLocked"])
            selected_match = next(
                match
                for match in state["round"]["matches"]
                if match["id"] == created_match["id"]
            )
            self.assertEqual(selected_match["boostedUserIds"], [player_id])
            for requested_match in (earlier["id"], None):
                status, error = self.request_json(
                    "/api/boost",
                    "PUT",
                    {"matchId": requested_match},
                    self.player_cookie,
                )
                self.assertEqual(status, 409)
                self.assertIn("travado", error["error"])
        finally:
            with app.connect_db() as db:
                if round_id is not None:
                    db.execute("DELETE FROM rounds WHERE id = ?", (round_id,))
                for previous_id, previous_status in previous_statuses.items():
                    db.execute(
                        "UPDATE rounds SET status = ? WHERE id = ?",
                        (previous_status, previous_id),
                    )

    def test_round_action_alerts_cover_missing_picks_and_boost_until_resolved(self):
        with app.connect_db() as db:
            previous_statuses = {
                row["id"]: row["status"]
                for row in db.execute("SELECT id, status FROM rounds")
            }
            tournament = db.execute(
                "SELECT id FROM tournaments ORDER BY id LIMIT 1"
            ).fetchone()
            player_id = db.execute(
                "SELECT id FROM users WHERE email = ?",
                ("torcedor@futscores.com",),
            ).fetchone()["id"]
        round_id = None
        try:
            status, created_round = self.request_json(
                "/api/admin/rounds",
                "POST",
                {"name": "Alertas da rodada", "dateRange": "Teste", "prizeCents": 500},
                self.admin_cookie,
            )
            self.assertEqual(status, 201)
            round_id = created_round["id"]
            payload = {
                "home": "Palmeiras",
                "away": "Santos",
                "startsAt": (datetime.now(timezone.utc) + timedelta(days=2)).isoformat(),
            }
            if tournament:
                payload["tournamentId"] = tournament["id"]
            status, match = self.request_json(
                f"/api/admin/rounds/{round_id}/matches",
                "POST",
                payload,
                self.admin_cookie,
            )
            self.assertEqual(status, 201)

            _, state = self.request_json("/api/state", cookie=self.player_cookie)
            action_ids = {
                notification["id"]
                for notification in state["notifications"]
                if notification["type"] == "round_action"
            }
            self.assertIn("pending-picks", action_ids)
            self.assertIn("pending-boost", action_ids)

            status, _ = self.request_json(
                "/api/picks",
                "PUT",
                {"picks": [{"matchId": match["id"], "home": 1, "away": 0}]},
                self.player_cookie,
            )
            self.assertEqual(status, 200)
            status, _ = self.request_json(
                "/api/boost",
                "PUT",
                {"matchId": match["id"]},
                self.player_cookie,
            )
            self.assertEqual(status, 200)

            _, state = self.request_json("/api/state", cookie=self.player_cookie)
            self.assertFalse(
                any(
                    notification["type"] == "round_action"
                    for notification in state["notifications"]
                )
            )
        finally:
            with app.connect_db() as db:
                if round_id is not None:
                    db.execute("DELETE FROM rounds WHERE id = ?", (round_id,))
                for previous_id, previous_status in previous_statuses.items():
                    db.execute(
                        "UPDATE rounds SET status = ? WHERE id = ?",
                        (previous_status, previous_id),
                    )

    def test_only_the_user_selected_match_is_doubled_even_if_another_is_final(self):
        with app.connect_db() as db:
            user = db.execute(
                "SELECT id FROM users WHERE email = ?",
                ("torcedor@futscores.com",),
            ).fetchone()
            now = datetime.now(timezone.utc)
            first_kickoff = now + timedelta(days=3)
            final_kickoff = first_kickoff + timedelta(hours=2)
            round_id = db.execute(
                """
                INSERT INTO rounds(name, date_range, status, prize_cents, scoring_version)
                VALUES (?, ?, 'active', ?, ?) RETURNING id
                """,
                ("Booster selecionado", "Teste", 500, app.CURRENT_SCORING_VERSION),
            ).fetchone()[0]
            first_match_id = db.execute(
                """
                INSERT INTO matches(round_id, starts_at, home_team, away_team,
                                    home_result, away_result)
                VALUES (?, ?, ?, ?, ?, ?) RETURNING id
                """,
                (
                    round_id,
                    first_kickoff.isoformat(),
                    "Palmeiras",
                    "Santos",
                    None,
                    None,
                ),
            ).fetchone()[0]
            final_match_id = db.execute(
                """
                INSERT INTO matches(round_id, starts_at, home_team, away_team,
                                    home_result, away_result, is_final)
                VALUES (?, ?, ?, ?, ?, ?, TRUE) RETURNING id
                """,
                (
                    round_id,
                    final_kickoff.isoformat(),
                    "Flamengo",
                    "Ceará",
                    None,
                    None,
                ),
            ).fetchone()[0]
            db.execute(
                """
                INSERT INTO payments(round_id, user_id, paid, paid_at)
                VALUES (?, ?, TRUE, ?)
                """,
                (round_id, user["id"], now.isoformat()),
            )
            db.executemany(
                """
                INSERT INTO picks(user_id, match_id, home_score, away_score)
                VALUES (?, ?, ?, ?)
                """,
                [
                    (user["id"], first_match_id, 2, 1),
                    (user["id"], final_match_id, 1, 0),
                ],
            )
            db.execute(
                "INSERT INTO round_boosters(round_id, user_id, match_id) VALUES (?, ?, ?)",
                (round_id, user["id"], first_match_id),
            )
            past=now-timedelta(days=1)
            db.execute("UPDATE payments SET paid_at=? WHERE round_id=?",((past-timedelta(days=1)).isoformat(),round_id))
            db.execute("UPDATE matches SET starts_at=?,home_result=2,away_result=1 WHERE id=?",(past.isoformat(),first_match_id))
            db.execute("UPDATE matches SET starts_at=?,home_result=1,away_result=0 WHERE id=?",((past+timedelta(hours=2)).isoformat(),final_match_id))
            db.execute("UPDATE rounds SET status='finished' WHERE id=?",(round_id,))
            round_row = db.execute(
                "SELECT * FROM rounds WHERE id = ?", (round_id,)
            ).fetchone()
            try:
                details = app.calculate_round_score_details(db, round_id)
                self.assertEqual(details[first_match_id][user["id"]]["points"], 20)
                self.assertTrue(details[first_match_id][user["id"]]["boosted"])
                self.assertEqual(details[final_match_id][user["id"]]["points"], 10)
                self.assertFalse(details[final_match_id][user["id"]]["boosted"])
                summary = app.make_finished_round_summary(db, round_row, user["id"])
                self.assertEqual(summary["userPoints"], 30)
                self.assertTrue(summary["matches"][0]["userBoosted"])
                self.assertFalse(summary["matches"][1]["userBoosted"])
            finally:
                db.execute("DELETE FROM rounds WHERE id = ?", (round_id,))

    def test_manual_boost_doubles_the_underdog_bonus_too(self):
        created_user_ids = []
        with app.connect_db() as db:
            subject = db.execute(
                "SELECT id FROM users WHERE email = ?",
                ("torcedor@futscores.com",),
            ).fetchone()
            now = datetime.now(timezone.utc)
            kickoff = now + timedelta(days=4)
            round_id = db.execute(
                """
                INSERT INTO rounds(name, date_range, status, prize_cents, scoring_version)
                VALUES (?, ?, 'active', ?, ?) RETURNING id
                """,
                ("Bônus azarão com 2×", "Teste", 500, app.CURRENT_SCORING_VERSION),
            ).fetchone()[0]
            match_id = db.execute(
                """
                INSERT INTO matches(round_id, starts_at, home_team, away_team,
                                    home_result, away_result)
                VALUES (?, ?, ?, ?, ?, ?) RETURNING id
                """,
                (round_id, kickoff.isoformat(), "Palmeiras", "Santos", None, None),
            ).fetchone()[0]
            try:
                other_user_ids = []
                for index in range(11):
                    other_user_ids.append(
                        db.execute(
                            """
                            INSERT INTO users(name, email, password_hash, team)
                            VALUES (?, ?, ?, ?) RETURNING id
                            """,
                            (
                                f"Teste bônus {index}",
                                f"boost-underdog-{index}@example.com",
                                "unused-test-hash",
                                "Santos",
                            ),
                        ).fetchone()[0]
                    )
                created_user_ids.extend(other_user_ids)
                all_user_ids = [subject["id"], *other_user_ids]
                db.executemany(
                    """
                    INSERT INTO payments(round_id, user_id, paid, paid_at)
                    VALUES (?, ?, TRUE, ?)
                    """,
                    [(round_id, user_id, now.isoformat()) for user_id in all_user_ids],
                )
                db.executemany(
                    """
                    INSERT INTO picks(user_id, match_id, home_score, away_score)
                    VALUES (?, ?, ?, ?)
                    """,
                    [
                        (subject["id"], match_id, 1, 0),
                        (other_user_ids[0], match_id, 1, 0),
                        *[
                            (user_id, match_id, 0, 1)
                            for user_id in other_user_ids[1:]
                        ],
                    ],
                )
                db.execute(
                    "INSERT INTO round_boosters(round_id, user_id, match_id) "
                    "VALUES (?, ?, ?)",
                    (round_id, subject["id"], match_id),
                )
                past=now-timedelta(days=1)
                db.execute("UPDATE payments SET paid_at=? WHERE round_id=?",((past-timedelta(days=1)).isoformat(),round_id))
                db.execute("UPDATE matches SET starts_at=?,home_result=2,away_result=1 WHERE id=?",(past.isoformat(),match_id))
                db.execute("UPDATE rounds SET status='finished' WHERE id=?",(round_id,))
                details = app.calculate_round_score_details(db, round_id)
                subject_score = details[match_id][subject["id"]]
                self.assertEqual(subject_score["points"], 22)
                self.assertTrue(subject_score["boosted"])
                self.assertIn(
                    {"label": "Bônus do azarão", "points": 10},
                    subject_score["breakdown"],
                )
            finally:
                db.execute("DELETE FROM rounds WHERE id = ?", (round_id,))
                if created_user_ids:
                    db.executemany(
                        "DELETE FROM users WHERE id = ?",
                        [(user_id,) for user_id in created_user_ids],
                    )

    def test_pix_payment_settings_are_admin_managed_and_visible_to_players(self):
        status, initial_settings = self.request_json(
            "/api/payment-info", cookie=self.player_cookie
        )
        self.assertEqual(status, 200)
        self.assertIsNone(initial_settings["pixKey"])
        self.assertIsNone(initial_settings["qrImageData"])

        png_data = base64.b64encode(b"\x89PNG\r\n\x1a\n").decode("ascii")
        status, error = self.request_json(
            "/api/admin/payment-settings",
            "PUT",
            {
                "pixKey": " pix@example.com ",
                "qrImageData": f"data:image/png;base64,{png_data}",
            },
            self.player_cookie,
        )
        self.assertEqual(status, 403)

        try:
            status, result = self.request_json(
                "/api/admin/payment-settings",
                "PUT",
                {
                    "pixKey": " pix@example.com ",
                    "qrImageData": f"data:image/png;base64,{png_data}",
                },
                self.admin_cookie,
            )
            self.assertEqual(status, 200)
            self.assertTrue(result["ok"])
            _, payment_settings = self.request_json(
                "/api/payment-info", cookie=self.player_cookie
            )
            self.assertEqual(payment_settings["pixKey"], "pix@example.com")
            self.assertEqual(
                payment_settings["qrImageData"],
                f"data:image/png;base64,{png_data}",
            )
            _, admin_state = self.request_json(
                "/api/admin", cookie=self.admin_cookie
            )
            self.assertEqual(admin_state["paymentSettings"], payment_settings)

            status, error = self.request_json(
                "/api/admin/payment-settings",
                "PUT",
                {
                    "pixKey": "pix@example.com",
                    "qrImageData": "data:image/png;base64,not-valid-base64!",
                },
                self.admin_cookie,
            )
            self.assertEqual(status, 400)
            self.assertIn("inválida", error["error"])
            _, unchanged_settings = self.request_json(
                "/api/payment-info", cookie=self.player_cookie
            )
            self.assertEqual(unchanged_settings, payment_settings)
        finally:
            with app.connect_db() as db:
                db.execute(
                    "DELETE FROM app_settings WHERE key IN (?, ?)",
                    ("pix_payment_key", "pix_payment_qr"),
                )

    def test_homepage_logo_is_served_as_png(self):
        with urlopen(self.base_url + "/static/futscores-logo.png") as response:
            self.assertEqual(response.status, 200)
            self.assertEqual(response.headers["Content-Type"], "image/png")
            self.assertTrue(response.read().startswith(b"\x89PNG\r\n\x1a\n"))

    def test_sofascore_font_is_served_as_truetype(self):
        with urlopen(self.base_url + "/static/SofascoreSans-Bold.ttf") as response:
            self.assertEqual(response.status, 200)
            self.assertEqual(response.headers["Content-Type"], "font/ttf")
            self.assertTrue(response.read().startswith(b"\x00\x01\x00\x00"))

    def test_match_stays_live_until_final_result_is_saved(self):
        kickoff = datetime(2026, 11, 1, 12, 0, tzinfo=timezone.utc)
        starts_at = kickoff.isoformat()

        self.assertFalse(app.match_is_live(starts_at, kickoff - timedelta(seconds=1)))
        self.assertTrue(app.match_is_live(starts_at, kickoff))
        self.assertTrue(app.match_is_live(starts_at, kickoff + timedelta(hours=1, minutes=59)))
        self.assertTrue(app.match_is_live(starts_at, kickoff + timedelta(days=1)))
        self.assertTrue(
            app.match_is_live(
                starts_at,
                kickoff + timedelta(days=1),
                home_result=2,
            )
        )
        self.assertFalse(
            app.match_is_live(
                starts_at,
                kickoff + timedelta(days=1),
                home_result=2,
                away_result=1,
            )
        )

    def test_cancelled_match_is_excluded_and_payment_deadline_moves_to_next_match(self):
        status, created_round = self.request_json(
            "/api/admin/rounds",
            "POST",
            {"name": "Rodada com jogo anulado", "dateRange": "Teste", "prizeCents": 500},
            self.admin_cookie,
        )
        self.assertEqual(status, 201)
        round_id = created_round["id"]
        first_kickoff = datetime.now(timezone.utc) + timedelta(days=1)
        second_kickoff = first_kickoff + timedelta(hours=1)
        matches = []
        for home, away, kickoff in (
            ("Palmeiras", "Santos", first_kickoff),
            ("Flamengo", "Ceará", second_kickoff),
        ):
            status, created_match = self.request_json(
                f"/api/admin/rounds/{round_id}/matches",
                "POST",
                {"home": home, "away": away, "startsAt": kickoff.isoformat()},
                self.admin_cookie,
            )
            self.assertEqual(status, 201)
            matches.append(created_match["id"])

        player_id = self.request_json("/api/state", cookie=self.player_cookie)[1]["user"]["id"]
        status, _ = self.request_json(
            f"/api/admin/payments/{round_id}/{player_id}",
            "PUT",
            {"paid": True},
            self.admin_cookie,
        )
        self.assertEqual(status, 200)
        paid_between_kickoffs = (first_kickoff + timedelta(minutes=15)).isoformat()
        with app.connect_db() as db:
            db.execute(
                "UPDATE payments SET paid_at = ? WHERE round_id = ? AND user_id = ?",
                (paid_between_kickoffs, round_id, player_id),
            )

        status, _ = self.request_json(
            "/api/picks",
            "PUT",
            {
                "picks": [
                    {"matchId": matches[0], "home": 2, "away": 1},
                    {"matchId": matches[1], "home": 1, "away": 0},
                ]
            },
            self.player_cookie,
        )
        self.assertEqual(status, 200)
        first_kickoff = datetime.now(timezone.utc)-timedelta(hours=3)
        second_kickoff = first_kickoff+timedelta(hours=1)
        with app.connect_db() as db:
            db.execute("UPDATE matches SET starts_at=? WHERE id=?",(first_kickoff.isoformat(),matches[0]))
            db.execute("UPDATE matches SET starts_at=? WHERE id=?",(second_kickoff.isoformat(),matches[1]))
            db.execute("UPDATE payments SET paid_at=? WHERE round_id=? AND user_id=?",((first_kickoff+timedelta(minutes=15)).isoformat(),round_id,player_id))
        for match_id, home, away, kickoff in (
            (matches[0], "Palmeiras", "Santos", first_kickoff),
            (matches[1], "Flamengo", "Ceará", second_kickoff),
        ):
            status, _ = self.request_json(
                f"/api/admin/matches/{match_id}",
                "PUT",
                {
                    "home": home,
                    "away": away,
                    "startsAt": kickoff.isoformat(),
                    "homeResult": 2 if match_id == matches[0] else 1,
                    "awayResult": 1 if match_id == matches[0] else 0,
                },
                self.admin_cookie,
            )
            self.assertEqual(status, 200)

        _, before_cancel = self.request_json("/api/state", cookie=self.player_cookie)
        self.assertFalse(before_cancel["round"]["eligible"])
        self.assertEqual(before_cancel["round"]["paymentDeadline"], first_kickoff.isoformat())

        status, _ = self.request_json(
            f"/api/admin/matches/{matches[0]}",
            "PUT",
            {
                "home": "Palmeiras",
                "away": "Santos",
                "startsAt": first_kickoff.isoformat(),
                "homeResult": 2,
                "awayResult": 1,
                "cancelled": True,
            },
            self.admin_cookie,
        )
        self.assertEqual(status, 200)
        _, after_cancel = self.request_json("/api/state", cookie=self.player_cookie)
        self.assertTrue(after_cancel["round"]["eligible"])
        self.assertEqual(after_cancel["round"]["paymentDeadline"], second_kickoff.isoformat())
        cancelled_match = after_cancel["round"]["matches"][0]
        self.assertTrue(cancelled_match["cancelled"])
        self.assertEqual(cancelled_match["pick"], [2, 1])
        self.assertIsNone(cancelled_match["homeResult"])
        self.assertIsNone(cancelled_match["pickPoints"])

        status, error = self.request_json(
            "/api/picks",
            "PUT",
            {"picks": [{"matchId": matches[0], "home": 1, "away": 0}]},
            self.player_cookie,
        )
        self.assertEqual(status, 409)
        self.assertIn("anulada", error["error"])

        _, admin_state = self.request_json("/api/admin", cookie=self.admin_cookie)
        admin_round = next(item for item in admin_state["rounds"] if item["id"] == round_id)
        self.assertTrue(admin_round["matches"][0]["cancelled"])
        self.assertIsNone(admin_round["matches"][0]["homeResult"])

        status, _ = self.request_json(
            f"/api/admin/rounds/{round_id}",
            "PUT",
            {
                "name": "Rodada com jogo anulado",
                "dateRange": "Teste",
                "prizeCents": 500,
                "status": "finished",
            },
            self.admin_cookie,
        )
        self.assertEqual(status, 200)
        _, final_state = self.request_json("/api/state", cookie=self.player_cookie)
        self.assertEqual(final_state["finishedRound"]["userPoints"], 10)
        self.assertEqual(final_state["finishedRound"]["userExact"], 1)
        cancelled_result = final_state["finishedRound"]["matches"][0]
        self.assertTrue(cancelled_result["cancelled"])
        self.assertEqual(cancelled_result["userPick"], [2, 1])
        self.assertEqual(cancelled_result["userPoints"], 0)
        self.assertFalse(cancelled_result["userExact"])
        history_round = next(
            item for item in final_state["history"] if item["id"] == round_id
        )
        self.assertEqual(history_round["points"], 10)
        self.assertEqual(history_round["exact"], 1)
        self.assertEqual(history_round["matches"][0]["pickPoints"], 0)
        status, _ = self.request_json(
            f"/api/admin/payouts/{round_id}/{player_id}",
            "PUT",
            {"paid": True},
            self.admin_cookie,
        )
        self.assertEqual(status, 200)
        status, error = self.request_json(
            f"/api/admin/matches/{matches[0]}",
            "PUT",
            {
                "home": "Palmeiras",
                "away": "Santos",
                "startsAt": first_kickoff.isoformat(),
                "homeResult": None,
                "awayResult": None,
                "cancelled": False,
            },
            self.admin_cookie,
        )
        self.assertEqual(status, 409)
        self.assertIn("Reverta os prêmios", error["error"])
        status, _ = self.request_json(
            f"/api/admin/payouts/{round_id}/{player_id}",
            "PUT",
            {"paid": False},
            self.admin_cookie,
        )
        self.assertEqual(status, 200)

    def test_player_can_save_private_contact_details(self):
        try:
            status, _ = self.request_json(
                "/api/profile",
                "PUT",
                {"phone": "(11) 99999-1234", "pixKey": "pix@example.com"},
                self.player_cookie,
            )
            self.assertEqual(status, 200)
            _, state = self.request_json("/api/state", cookie=self.player_cookie)
            self.assertEqual(state["user"]["phone"], "(11) 99999-1234")
            self.assertEqual(state["user"]["pixKey"], "pix@example.com")
            for member in state["standings"]:
                self.assertNotIn("phone", member)
                self.assertNotIn("pixKey", member)

            status, error = self.request_json(
                "/api/profile",
                "PUT",
                {"phone": "123", "pixKey": ""},
                self.player_cookie,
            )
            self.assertEqual(status, 400)
            self.assertIn("telefone válido", error["error"])

            _, admin_state = self.request_json("/api/admin", cookie=self.admin_cookie)
            admin_member = next(
                item for item in admin_state["members"]
                if item["email"] == "torcedor@futscores.com"
            )
            self.assertNotIn("phone", admin_member)
            self.assertNotIn("pixKey", admin_member)
        finally:
            with app.connect_db() as db:
                db.execute(
                    "UPDATE users SET phone = NULL, pix_key = NULL WHERE email = ?",
                    ("torcedor@futscores.com",),
                )

    def test_admin_audit_log_records_changes(self):
        status, created = self.request_json(
            "/api/admin/tournaments",
            "POST",
            {"name": "Auditoria de teste"},
            self.admin_cookie,
        )
        self.assertEqual(status, 201)
        try:
            status, admin_state = self.request_json(
                "/api/admin", cookie=self.admin_cookie
            )
            self.assertEqual(status, 200)
            entry = next(
                item for item in admin_state["auditLog"]
                if item["entityId"] == str(created["id"])
            )
            self.assertEqual(entry["action"], "created")
            self.assertEqual(entry["entityType"], "tournament")
            self.assertEqual(entry["actorName"], "Administrador")
            self.assertEqual(entry["details"]["name"], "Auditoria de teste")
        finally:
            self.request_json(
                f"/api/admin/tournaments/{created['id']}",
                "DELETE",
                cookie=self.admin_cookie,
            )

    def test_admin_audit_log_hides_team_updates_but_keeps_other_team_events(self):
        status, created = self.request_json(
            "/api/admin/teams",
            "POST",
            {"name": "Time auditoria", "crestUrl": "https://example.com/crest.png"},
            self.admin_cookie,
        )
        self.assertEqual(status, 201)
        team_id = created["id"]
        try:
            status, _ = self.request_json(
                f"/api/admin/teams/{team_id}",
                "PUT",
                {"name": "Time auditoria atualizado", "crestUrl": ""},
                self.admin_cookie,
            )
            self.assertEqual(status, 200)

            status, admin_state = self.request_json(
                "/api/admin", cookie=self.admin_cookie
            )
            self.assertEqual(status, 200)
            team_entries = [
                entry for entry in admin_state["auditLog"]
                if entry["entityType"] == "team"
                and entry["entityId"] == str(team_id)
            ]
            self.assertEqual([entry["action"] for entry in team_entries], ["created"])
        finally:
            self.request_json(
                f"/api/admin/teams/{team_id}",
                "DELETE",
                cookie=self.admin_cookie,
            )

    def test_player_state_only_notifies_upcoming_matches_without_a_pick(self):
        kickoff = datetime.now(timezone.utc) + timedelta(hours=12)
        with app.connect_db() as db:
            cursor = db.execute(
                """
                INSERT INTO rounds(name, date_range, status, prize_cents)
                VALUES ('Avisos de teste', 'Teste', 'active', 500) RETURNING id
                """
            )
            round_id = cursor.fetchone()[0]
            cursor = db.execute(
                """
                INSERT INTO matches(round_id, starts_at, home_team, away_team)
                VALUES (?, ?, 'Palmeiras', 'Santos') RETURNING id
                """,
                (round_id, kickoff.isoformat()),
            )
            match_id = cursor.fetchone()[0]
            player_id = db.execute(
                "SELECT id FROM users WHERE email = 'torcedor@futscores.com'"
            ).fetchone()["id"]
        try:
            notifications = app.make_state(player_id)["notifications"]
            self.assertTrue(
                any(
                    item["type"] == "reminder"
                    and "Palmeiras × Santos" in item["message"]
                    for item in notifications
                )
            )
            with app.connect_db() as db:
                db.execute(
                    """
                    INSERT INTO picks(user_id, match_id, home_score, away_score)
                    VALUES (?, ?, 1, 0)
                    """,
                    (player_id, match_id),
                )
            notifications = app.make_state(player_id)["notifications"]
            self.assertFalse(
                any(item.get("matchId") == match_id for item in notifications)
            )
            with app.connect_db() as db:
                db.execute("DELETE FROM picks WHERE user_id = ? AND match_id = ?", (player_id, match_id))
                db.execute(
                    "UPDATE matches SET starts_at = ? WHERE id = ?",
                    (
                        (datetime.now(timezone.utc) - timedelta(hours=3)).isoformat(),
                        match_id,
                    ),
                )
            match_state = next(
                item for item in app.make_state(player_id)["round"]["matches"]
                if item["id"] == match_id
            )
            self.assertTrue(match_state["live"])
            with app.connect_db() as db:
                db.execute(
                    """
                    UPDATE matches SET starts_at = ?, home_result = 2, away_result = 1
                    WHERE id = ?
                    """,
                    (
                        (datetime.now(timezone.utc) - timedelta(hours=1)).isoformat(),
                        match_id,
                    ),
                )
            notifications = app.make_state(player_id)["notifications"]
            action_ids = {
                notification["id"]
                for notification in notifications
                if notification["type"] == "round_action"
            }
            self.assertIn("missed-picks", action_ids)
            self.assertIn("missed-boost", action_ids)
            match_state = next(
                item for item in app.make_state(player_id)["round"]["matches"]
                if item["id"] == match_id
            )
            self.assertEqual((match_state["homeResult"], match_state["awayResult"]), (2, 1))
            self.assertFalse(match_state["live"])
        finally:
            with app.connect_db() as db:
                db.execute("DELETE FROM rounds WHERE id = ?", (round_id,))

    def test_admin_can_create_round_add_match_publish_result_and_record_payment(self):
        kickoff = (datetime.now(timezone.utc) + timedelta(days=7)).isoformat()
        status, created = self.request_json(
            "/api/admin/rounds",
            "POST",
            {"name": "Semana de teste", "dateRange": "24/10 a 25/10", "prizeCents": 750},
            self.admin_cookie,
        )
        self.assertEqual(status, 201)
        round_id = created["id"]

        status, match_created = self.request_json(
            f"/api/admin/rounds/{round_id}/matches",
            "POST",
            {
                "home": "Palmeiras",
                "away": "Santos",
                "startsAt": kickoff,
            },
            self.admin_cookie,
        )
        self.assertEqual(status, 201)
        match_id = match_created["id"]

        status, _ = self.request_json(
            "/api/picks",
            "PUT",
            {"picks": [{"matchId": match_id, "home": 2, "away": 1}]},
            self.player_cookie,
        )
        self.assertEqual(status, 200)

        _, admin_state = self.request_json("/api/admin", cookie=self.admin_cookie)
        member = next(
            item for item in admin_state["members"]
            if item["email"] == "torcedor@futscores.com"
        )
        status, _ = self.request_json(
            f"/api/admin/payments/{round_id}/{member['id']}",
            "PUT",
            {"paid": True},
            self.admin_cookie,
        )
        self.assertEqual(status, 200)

        kickoff = self.advance_fixture(round_id)
        status, _ = self.request_json(
            f"/api/admin/matches/{match_id}",
            "PUT",
            {
                "home": "Palmeiras",
                "away": "Santos",
                "startsAt": kickoff,
                "homeResult": 2,
                "awayResult": 1,
            },
            self.admin_cookie,
        )
        self.assertEqual(status, 200)

        _, updated_admin_state = self.request_json("/api/admin", cookie=self.admin_cookie)
        saved_round = next(
            item for item in updated_admin_state["rounds"] if item["id"] == round_id
        )
        self.assertEqual(saved_round["matches"][0]["homeResult"], 2)
        self.assertIn(member["id"], saved_round["paidUserIds"])

        _, player_state = self.request_json("/api/state", cookie=self.player_cookie)
        self.assertTrue(player_state["round"]["paymentPaid"])

        status, _ = self.request_json(
            f"/api/admin/rounds/{round_id}",
            "PUT",
            {
                "name": "Semana de teste",
                "dateRange": "24/10 a 25/10",
                "prizeCents": 750,
                "status": "finished",
            },
            self.admin_cookie,
        )
        self.assertEqual(status, 200)
        _, player_state = self.request_json("/api/state", cookie=self.player_cookie)
        self.assertEqual(player_state["round"]["status"], "finished")
        self.assertEqual(player_state["history"][0]["points"], 10)
        historical_match = player_state["history"][0]["matches"][0]
        self.assertEqual(historical_match["pick"], [2, 1])
        self.assertEqual(historical_match["pickPoints"], 10)
        self.assertEqual(historical_match["otherPicks"], [])
        status, error = self.request_json(
            "/api/picks",
            "PUT",
            {"picks": []},
            self.player_cookie,
        )
        self.assertEqual(status, 409)
        self.assertIn("rodada aberta", error["error"])

    def test_admin_manages_teams_and_player_accounts(self):
        status, created_team = self.request_json(
            "/api/admin/teams",
            "POST",
            {"name": "Time de teste", "crestUrl": "https://example.com/crest.png"},
            self.admin_cookie,
        )
        self.assertEqual(status, 201)
        team_id = created_team["id"]
        _, teams = self.request_json("/api/teams")
        created_catalog_team = next(team for team in teams["teams"] if team["id"] == team_id)
        self.assertEqual(created_catalog_team["crestUrl"], "https://example.com/crest.png")

        status, _ = self.request_json(
            f"/api/admin/teams/{team_id}",
            "PUT",
            {"name": "Time renomeado", "crestUrl": ""},
            self.admin_cookie,
        )
        self.assertEqual(status, 200)
        _, teams = self.request_json("/api/teams")
        renamed_team = next(team for team in teams["teams"] if team["id"] == team_id)
        self.assertEqual(renamed_team["name"], "Time renomeado")
        self.assertIsNone(renamed_team["crestUrl"])

        status, _ = self.request_json(
            f"/api/admin/teams/{team_id}",
            "PUT",
            {"name": "Inválido", "crestUrl": "javascript:alert(1)"},
            self.admin_cookie,
        )
        self.assertEqual(status, 400)
        status, _ = self.request_json(
            f"/api/admin/teams/{team_id}",
            "DELETE",
            cookie=self.admin_cookie,
        )
        self.assertEqual(status, 200)

        member = next(
            item for item in self.request_json("/api/admin", cookie=self.admin_cookie)[1]["members"]
            if item["email"] == "torcedor@futscores.com"
        )
        status, _ = self.request_json(
            f"/api/admin/members/{member['id']}",
            "PUT",
            {"blocked": True},
            self.admin_cookie,
        )
        self.assertEqual(status, 200)
        status, _ = self.request_json("/api/state", cookie=self.player_cookie)
        self.assertEqual(status, 401)
        status, _ = self.request_json(
            "/api/login",
            "POST",
            {"email": "torcedor@futscores.com", "password": "torcida123"},
        )
        self.assertEqual(status, 403)

        status, _ = self.request_json(
            f"/api/admin/members/{member['id']}",
            "PUT",
            {"blocked": False},
            self.admin_cookie,
        )
        self.assertEqual(status, 200)
        status, created_member = self.request_json(
            "/api/register",
            "POST",
            {
                "adultConfirmed": True,
                "termsAccepted": True,
                "privacyAcknowledged": True,
                "policyVersion": app.current_policy_document()[1],
                "name": "Conta para excluir",
                "email": "excluir@example.com",
                "password": "senhaSegura123",
                "team": "Palmeiras",
            },
        )
        self.assertEqual(status, 200)
        deleted_cookie = self.login("excluir@example.com", "senhaSegura123")
        status, _ = self.request_json(
            f"/api/admin/members/{created_member['user']['id']}",
            "DELETE",
            cookie=self.admin_cookie,
        )
        self.assertEqual(status, 200)
        status, _ = self.request_json("/api/state", cookie=deleted_cookie)
        self.assertEqual(status, 401)

    def test_competitor_picks_are_hidden_until_kickoff_and_match_points_are_returned(self):
        status, created_round = self.request_json(
            "/api/admin/rounds",
            "POST",
            {"name": "Rodada de comparação", "dateRange": "Teste", "prizeCents": 500},
            self.admin_cookie,
        )
        self.assertEqual(status, 201)
        kickoff = datetime.now(timezone.utc) + timedelta(days=1)
        status, created_match = self.request_json(
            f"/api/admin/rounds/{created_round['id']}/matches",
            "POST",
            {
                "home": "Palmeiras",
                "away": "Santos",
                "startsAt": kickoff.isoformat(),
            },
            self.admin_cookie,
        )
        self.assertEqual(status, 201)
        match_id = created_match["id"]

        status, created_user = self.request_json(
            "/api/register",
            "POST",
            {
                "adultConfirmed": True,
                "termsAccepted": True,
                "privacyAcknowledged": True,
                "policyVersion": app.current_policy_document()[1],
                "name": "Outro jogador",
                "email": "outro-jogador@example.com",
                "password": "senhaSegura123",
                "team": "Santos",
            },
        )
        self.assertEqual(status, 200)
        other_cookie = self.login("outro-jogador@example.com", "senhaSegura123")
        _, admin_state = self.request_json("/api/admin", cookie=self.admin_cookie)
        existing_player_id = next(
            member["id"] for member in admin_state["members"]
            if member["email"] == "torcedor@futscores.com"
        )
        for user_id in (existing_player_id, created_user["user"]["id"]):
            status, _ = self.request_json(
                f"/api/admin/payments/{created_round['id']}/{user_id}",
                "PUT",
                {"paid": True},
                self.admin_cookie,
            )
            self.assertEqual(status, 200)

        for cookie, score in ((self.player_cookie, (0, 0)), (other_cookie, (0, 0))):
            status, _ = self.request_json(
                "/api/picks",
                "PUT",
                {"picks": [{"matchId": match_id, "home": score[0], "away": score[1]}]},
                cookie,
            )
            self.assertEqual(status, 200)

        status, _ = self.request_json(
            "/api/picks",
            "PUT",
            {"picks": [{"matchId": match_id, "home": 1, "away": 0}]},
            self.player_cookie,
        )
        self.assertEqual(status, 200)
        _, edited_before_kickoff = self.request_json(
            "/api/state", cookie=self.player_cookie
        )
        self.assertEqual(edited_before_kickoff["round"]["matches"][0]["pick"], [1, 0])

        status, _ = self.request_json(
            f"/api/admin/matches/{match_id}",
            "PUT",
            {
                "home": "Palmeiras",
                "away": "Santos",
                "startsAt": kickoff.isoformat(),
                "homeResult": None,
                "awayResult": None,
            },
            self.admin_cookie,
        )
        self.assertEqual(status, 200)
        _, before_kickoff = self.request_json("/api/state", cookie=self.player_cookie)
        hidden_match = before_kickoff["round"]["matches"][0]
        self.assertEqual(hidden_match["otherPicks"], [])
        self.assertIsNone(hidden_match["homeResult"])
        self.assertIsNone(hidden_match["pickPoints"])

        started_at = datetime.now(timezone.utc) - timedelta(minutes=1)
        with app.connect_db() as db:
            # Keep the test participant eligible after the fixture moves kickoff back.
            db.execute(
                "UPDATE payments SET paid_at = ? WHERE user_id IN (?, ?) AND round_id = ?",
                (
                    (started_at - timedelta(minutes=1)).isoformat(),
                    existing_player_id,
                    created_user["user"]["id"],
                    created_round["id"],
                ),
            )
        _, before_result = self.request_json("/api/state", cookie=self.player_cookie)
        before_result_points = {
            item["id"]: item["points"] for item in before_result["standings"]
        }
        status, _ = self.request_json(
            f"/api/admin/matches/{match_id}",
            "PUT",
            {
                "home": "Palmeiras",
                "away": "Santos",
                "startsAt": started_at.isoformat(),
                "homeResult": 1,
                "awayResult": 0,
            },
            self.admin_cookie,
        )
        self.assertEqual(status, 200)
        _, after_kickoff = self.request_json("/api/state", cookie=self.player_cookie)
        started_match = after_kickoff["round"]["matches"][0]
        self.assertFalse(started_match["live"])
        self.assertEqual(started_match["otherPicks"][0]["userId"], created_user["user"]["id"])
        self.assertEqual(started_match["otherPicks"][0]["pick"], [0, 0])
        self.assertEqual(started_match["pickPoints"], 15)
        self.assertEqual(started_match["otherPicks"][0]["points"], 2)
        updated_points = {
            item["id"]: item["points"] for item in after_kickoff["standings"]
        }
        self.assertEqual(
            updated_points[existing_player_id] - before_result_points.get(existing_player_id, 0),
            15,
        )
        self.assertEqual(
            updated_points[created_user["user"]["id"]]
            - before_result_points.get(created_user["user"]["id"], 0),
            2,
        )
        status, error = self.request_json(
            "/api/picks",
            "PUT",
            {"picks": [{"matchId": match_id, "home": 2, "away": 0}]},
            self.player_cookie,
        )
        self.assertEqual(status, 409)
        self.assertIn("partida já começou", error["error"])
        _, after_locked_edit = self.request_json(
            "/api/state", cookie=self.player_cookie
        )
        self.assertEqual(after_locked_edit["round"]["matches"][0]["pick"], [1, 0])

    def test_player_payment_summary_counts_round_contributions(self):
        status, _ = self.request_json(
            "/api/admin/rounds",
            "POST",
            {
                "name": "Resumo de pagamentos",
                "dateRange": "Teste",
                "prizeCents": 500,
            },
            self.admin_cookie,
        )
        self.assertEqual(status, 201)
        _, admin_state = self.request_json("/api/admin", cookie=self.admin_cookie)
        active_round = next(round_item for round_item in admin_state["rounds"] if round_item["status"] == "active")
        player = next(
            item for item in admin_state["members"]
            if item["email"] == "torcedor@futscores.com"
        )
        _, unpaid_state = self.request_json("/api/state", cookie=self.player_cookie)
        self.assertEqual(unpaid_state["round"]["userPaidCents"], 0)
        self.assertEqual(unpaid_state["round"]["totalCollectedCents"], 0)

        _, second_user = self.request_json(
            "/api/register",
            "POST",
            {
                "adultConfirmed": True,
                "termsAccepted": True,
                "privacyAcknowledged": True,
                "policyVersion": app.current_policy_document()[1],
                "name": "Contribuinte",
                "email": "contribuinte@example.com",
                "password": "senhaSegura123",
                "team": "Santos",
            },
        )
        for user_id in (player["id"], second_user["user"]["id"]):
            status, _ = self.request_json(
                f"/api/admin/payments/{active_round['id']}/{user_id}",
                "PUT",
                {"paid": True},
                self.admin_cookie,
            )
            self.assertEqual(status, 200)

        _, paid_state = self.request_json("/api/state", cookie=self.player_cookie)
        self.assertTrue(paid_state["round"]["paymentPaid"])
        self.assertEqual(
            paid_state["round"]["userPaidCents"],
            active_round["prizeCents"],
        )
        self.assertEqual(paid_state["round"]["paidCount"], 2)
        self.assertEqual(
            paid_state["round"]["totalCollectedCents"],
            active_round["prizeCents"] * 2,
        )

    def test_unpaid_picks_are_excluded_and_payment_closes_at_first_kickoff(self):
        status, created_round = self.request_json(
            "/api/admin/rounds",
            "POST",
            {"name": "Prazo de pagamento", "dateRange": "Teste", "prizeCents": 600},
            self.admin_cookie,
        )
        self.assertEqual(status, 201)
        round_id = created_round["id"]
        kickoff = datetime.now(timezone.utc) + timedelta(days=1)
        self.assertTrue(
            app.payment_is_eligible(
                True,
                (kickoff - timedelta(microseconds=1)).isoformat(),
                kickoff.isoformat(),
            )
        )
        self.assertFalse(
            app.payment_is_eligible(
                True,
                kickoff.isoformat(),
                kickoff.isoformat(),
            )
        )
        status, created_match = self.request_json(
            f"/api/admin/rounds/{round_id}/matches",
            "POST",
            {
                "home": "Palmeiras",
                "away": "Santos",
                "startsAt": kickoff.isoformat(),
            },
            self.admin_cookie,
        )
        self.assertEqual(status, 201)
        match_id = created_match["id"]
        status, future_match = self.request_json(
            f"/api/admin/rounds/{round_id}/matches",
            "POST",
            {
                "home": "Flamengo",
                "away": "Botafogo",
                "startsAt": (kickoff + timedelta(days=1)).isoformat(),
            },
            self.admin_cookie,
        )
        self.assertEqual(status, 201)
        future_match_id = future_match["id"]

        registered = []
        for name, email in (
            ("Participante pago", "pagamento-em-dia@example.com"),
            ("Participante pendente", "pagamento-pendente@example.com"),
        ):
            status, result = self.request_json(
                "/api/register",
                "POST",
                {
                    "adultConfirmed": True,
                    "termsAccepted": True,
                    "privacyAcknowledged": True,
                    "policyVersion": app.current_policy_document()[1],
                    "name": name,
                    "email": email,
                    "password": "senhaSegura123",
                    "team": "Santos",
                },
            )
            self.assertEqual(status, 200)
            registered.append(
                (result["user"]["id"], self.login(email, "senhaSegura123"))
            )

        for cookie, prediction in zip((item[1] for item in registered), ((1, 0), (0, 0))):
            status, _ = self.request_json(
                "/api/picks",
                "PUT",
                {
                    "picks": [
                        {
                            "matchId": match_id,
                            "home": prediction[0],
                            "away": prediction[1],
                        }
                    ]
                },
                cookie,
            )
            self.assertEqual(status, 200)

        paid_user_id, paid_cookie = registered[0]
        unpaid_user_id, _ = registered[1]
        status, _ = self.request_json(
            f"/api/admin/payments/{round_id}/{paid_user_id}",
            "PUT",
            {"paid": True},
            self.admin_cookie,
        )
        self.assertEqual(status, 200)

        _, admin_state = self.request_json("/api/admin", cookie=self.admin_cookie)
        saved_round = next(item for item in admin_state["rounds"] if item["id"] == round_id)
        unpaid_member = next(
            item for item in saved_round["participants"] if item["id"] == unpaid_user_id
        )
        self.assertTrue(unpaid_member["hasPicks"])
        self.assertEqual(unpaid_member["pickCount"], 1)
        self.assertFalse(unpaid_member["paid"])
        self.assertTrue(saved_round["paymentOpen"])

        started_at = datetime.now(timezone.utc) - timedelta(minutes=1)
        status, _ = self.request_json(
            f"/api/admin/matches/{match_id}",
            "PUT",
            {
                "home": "Palmeiras",
                "away": "Santos",
                "startsAt": started_at.isoformat(),
                "homeResult": 1,
                "awayResult": 0,
            },
            self.admin_cookie,
        )
        self.assertEqual(status, 200)
        with app.connect_db() as db:
            db.execute(
                "UPDATE payments SET paid_at = ? WHERE round_id = ? AND user_id = ?",
                (
                    (started_at - timedelta(minutes=1)).isoformat(),
                    round_id,
                    paid_user_id,
                ),
            )

        _, player_state = self.request_json("/api/state", cookie=paid_cookie)
        self.assertFalse(player_state["round"]["picksLocked"])
        visible_participants = player_state["round"]["participants"]
        self.assertEqual(
            {item["id"] for item in visible_participants},
            {paid_user_id},
        )
        self.assertTrue(visible_participants[0]["paid"])
        self.assertEqual(player_state["round"]["matches"][0]["otherPicks"], [])
        status, _ = self.request_json(
            "/api/picks",
            "PUT",
            {
                "picks": [
                    {"matchId": future_match_id, "home": 2, "away": 1}
                ]
            },
            paid_cookie,
        )
        self.assertEqual(status, 200)
        _, unpaid_state = self.request_json("/api/state", cookie=registered[1][1])
        self.assertTrue(unpaid_state["round"]["picksLocked"])
        action_alerts = {
            notification["id"]
            for notification in unpaid_state["notifications"]
            if notification["type"] == "round_action"
        }
        self.assertIn("pending-picks", action_alerts)
        self.assertIn("missed-boost", action_alerts)
        status, error = self.request_json(
            "/api/picks",
            "PUT",
            {
                "picks": [
                    {"matchId": future_match_id, "home": 2, "away": 1}
                ]
            },
            registered[1][1],
        )
        self.assertEqual(status, 409)
        self.assertIn("prazo de pagamento", error["error"])

        future_started_at = (datetime.now(timezone.utc)-timedelta(seconds=1)).isoformat()
        status, _ = self.request_json(
            f"/api/admin/matches/{future_match_id}",
            "PUT",
            {
                "home": "Flamengo",
                "away": "Botafogo",
                "startsAt": future_started_at,
                "homeResult": 0,
                "awayResult": 0,
            },
            self.admin_cookie,
        )
        self.assertEqual(status, 200)
        status, error = self.request_json(
            f"/api/admin/payments/{round_id}/{unpaid_user_id}",
            "PUT",
            {"paid": True},
            self.admin_cookie,
        )
        self.assertEqual(status, 409)
        self.assertIn("prazo", error["error"])
        _, admin_after_deadline = self.request_json("/api/admin", cookie=self.admin_cookie)
        closed_round = next(
            item for item in admin_after_deadline["rounds"] if item["id"] == round_id
        )
        self.assertFalse(closed_round["paymentOpen"])

        status, _ = self.request_json(
            f"/api/admin/rounds/{round_id}",
            "PUT",
            {
                "name": "Prazo de pagamento",
                "dateRange": "Teste",
                "prizeCents": 600,
                "status": "finished",
            },
            self.admin_cookie,
        )
        self.assertEqual(status, 200)
        _, finished_state = self.request_json("/api/state", cookie=paid_cookie)
        self.assertIn(paid_user_id, [entry["id"] for entry in finished_state["standings"]])
        self.assertNotIn(unpaid_user_id, [entry["id"] for entry in finished_state["standings"]])
        self.assertEqual(
            [winner["id"] for winner in finished_state["finishedRound"]["winners"]],
            [paid_user_id],
        )
        self.assertEqual(finished_state["finishedRound"]["poolCents"], 540)

    def test_round_standings_and_prize_are_scoped_to_each_round(self):
        now = datetime.now(timezone.utc)
        player_id = None

        def create_round_result(name, fee, prediction, result):
            nonlocal player_id
            status, created_round = self.request_json(
                "/api/admin/rounds",
                "POST",
                {"name": name, "dateRange": "Teste", "prizeCents": fee},
                self.admin_cookie,
            )
            self.assertEqual(status, 201)
            round_id = created_round["id"]
            status, created_match = self.request_json(
                f"/api/admin/rounds/{round_id}/matches",
                "POST",
                {
                    "home": "Palmeiras",
                    "away": "Santos",
                    "startsAt": (now + timedelta(days=7)).isoformat(),
                },
                self.admin_cookie,
            )
            self.assertEqual(status, 201)
            match_id = created_match["id"]
            status, _ = self.request_json(
                "/api/picks",
                "PUT",
                {
                    "picks": [
                        {
                            "matchId": match_id,
                            "home": prediction[0],
                            "away": prediction[1],
                        }
                    ]
                },
                self.player_cookie,
            )
            self.assertEqual(status, 200)
            _, admin_state = self.request_json("/api/admin", cookie=self.admin_cookie)
            player = next(
                member
                for member in admin_state["members"]
                if member["email"] == "torcedor@futscores.com"
            )
            player_id = player["id"]
            status, _ = self.request_json(
                f"/api/admin/payments/{round_id}/{player_id}",
                "PUT",
                {"paid": True},
                self.admin_cookie,
            )
            self.assertEqual(status, 200)

            kickoff = now - timedelta(minutes=5)
            status, _ = self.request_json(
                f"/api/admin/matches/{match_id}",
                "PUT",
                {
                    "home": "Palmeiras",
                    "away": "Santos",
                    "startsAt": kickoff.isoformat(),
                    "homeResult": result[0],
                    "awayResult": result[1],
                },
                self.admin_cookie,
            )
            self.assertEqual(status, 200)
            with app.connect_db() as db:
                db.execute(
                    "UPDATE payments SET paid_at = ? WHERE user_id = ? AND round_id = ?",
                    ((kickoff - timedelta(minutes=1)).isoformat(), player_id, round_id),
                )
            return round_id

        previous_round_id = create_round_result(
            "Classificação anterior isolada", 500, (2, 1), (2, 1)
        )
        current_round_id = create_round_result(
            "Classificação atual isolada", 700, (1, 0), (3, 1)
        )

        _, player_state = self.request_json("/api/state", cookie=self.player_cookie)
        current_user_standing = next(
            entry for entry in player_state["standings"] if entry["id"] == player_id
        )
        self.assertEqual(player_state["round"]["id"], current_round_id)
        self.assertEqual(player_state["round"]["prizePoolCents"], 630)
        self.assertEqual(current_user_standing["points"], 3)
        previous_round = next(
            item for item in player_state["history"] if item["id"] == previous_round_id
        )
        self.assertEqual(previous_round["points"], 10)
        self.assertEqual(previous_round["rank"], 1)
        self.assertEqual(previous_round["prizePoolCents"], 450)
        self.assertEqual(previous_round["standings"][0]["rank"], 1)

    def test_round_tiebreaks_prize_and_latest_result_movement(self):
        created_round_id = None
        registered_ids = []
        try:
            status, created_round = self.request_json(
                "/api/admin/rounds",
                "POST",
                {"name": "Desempate e movimento", "dateRange": "Teste", "prizeCents": 500},
                self.admin_cookie,
            )
            self.assertEqual(status, 201)
            created_round_id = created_round["id"]
            kickoff = (datetime.now(timezone.utc) + timedelta(days=7)).isoformat()
            match_ids = []
            for home, away in (
                ("Palmeiras", "Santos"),
                ("Flamengo", "Ceará"),
                ("Corinthians", "Grêmio"),
                ("Botafogo", "Vasco da Gama"),
            ):
                status, match = self.request_json(
                    f"/api/admin/rounds/{created_round_id}/matches",
                    "POST",
                    {"home": home, "away": away, "startsAt": kickoff},
                    self.admin_cookie,
                )
                self.assertEqual(status, 201)
                match_ids.append(match["id"])

            registered = []
            for name, email in (
                ("Desempate Alice", "desempate-alice@example.com"),
                ("Desempate Bruno", "desempate-bruno@example.com"),
            ):
                status, result = self.request_json(
                    "/api/register",
                    "POST",
                    {
                        "adultConfirmed": True,
                        "termsAccepted": True,
                        "privacyAcknowledged": True,
                        "policyVersion": app.current_policy_document()[1],
                        "name": name,
                        "email": email,
                        "password": "senhaSegura123",
                        "team": "Santos",
                    },
                )
                self.assertEqual(status, 200)
                registered_ids.append(result["user"]["id"])
                registered.append(
                    (result["user"]["id"], self.login(email, "senhaSegura123"))
                )

            player_state = self.request_json(
                "/api/state", cookie=self.player_cookie
            )[1]
            default_player_id = player_state["user"]["id"]
            predictions = (
                (self.player_cookie, [(3, 0), (3, 0), (2, 2), (2, 2)]),
                (registered[0][1], [(2, 1), None, None, None]),
                (registered[1][1], [(3, 2), (2, 2), (2, 2), None]),
            )
            for cookie, scores in predictions:
                status, _ = self.request_json(
                    "/api/picks",
                    "PUT",
                    {
                        "picks": [
                            {"matchId": match_id, "home": score[0], "away": score[1]}
                            for match_id, score in zip(match_ids, scores)
                            if score is not None
                        ]
                    },
                    cookie,
                )
                self.assertEqual(status, 200)

            for user_id in (default_player_id, *(item[0] for item in registered)):
                status, _ = self.request_json(
                    f"/api/admin/payments/{created_round_id}/{user_id}",
                    "PUT",
                    {"paid": True},
                    self.admin_cookie,
                )
                self.assertEqual(status, 200)

            kickoff = self.advance_fixture(created_round_id)
            result_by_match = {
                match_ids[0]: (2, 1),
                match_ids[1]: (2, 1),
                match_ids[2]: (2, 1),
                match_ids[3]: (2, 1),
            }
            with patch("app.qualifies_for_underdog_bonus", return_value=False):
                for match_id in match_ids[:1]:
                    status, _ = self.request_json(
                        f"/api/admin/matches/{match_id}",
                        "PUT",
                        {
                            "home": {
                                match_ids[0]: "Palmeiras",
                                match_ids[1]: "Flamengo",
                                match_ids[2]: "Corinthians",
                                match_ids[3]: "Botafogo",
                            }[match_id],
                            "away": {
                                match_ids[0]: "Santos",
                                match_ids[1]: "Ceará",
                                match_ids[2]: "Grêmio",
                                match_ids[3]: "Vasco da Gama",
                            }[match_id],
                            "startsAt": kickoff,
                            "homeResult": result_by_match[match_id][0],
                            "awayResult": result_by_match[match_id][1],
                        },
                        self.admin_cookie,
                    )
                    self.assertEqual(status, 200)

                _, first_result_state = self.request_json(
                    "/api/state", cookie=self.player_cookie
                )
                first_result_standings = {
                    item["id"]: item for item in first_result_state["standings"]
                }
                self.assertEqual(first_result_standings[registered[0][0]]["rank"], 1)
                self.assertEqual(first_result_standings[registered[1][0]]["rank"], 2)
                self.assertEqual(first_result_standings[default_player_id]["rank"], 3)
                self.assertEqual(
                    first_result_standings[registered[1][0]]["positionChange"], -1
                )
                self.assertEqual(
                    first_result_standings[default_player_id]["positionChange"], -2
                )

                for match_id in match_ids[1:]:
                    names = {
                        match_ids[1]: ("Flamengo", "Ceará"),
                        match_ids[2]: ("Corinthians", "Grêmio"),
                        match_ids[3]: ("Botafogo", "Vasco da Gama"),
                    }
                    status, _ = self.request_json(
                        f"/api/admin/matches/{match_id}",
                        "PUT",
                        {
                            "home": names[match_id][0],
                            "away": names[match_id][1],
                            "startsAt": kickoff,
                            "homeResult": result_by_match[match_id][0],
                            "awayResult": result_by_match[match_id][1],
                        },
                        self.admin_cookie,
                    )
                    self.assertEqual(status, 200)

                _, admin_state = self.request_json(
                    "/api/admin", cookie=self.admin_cookie
                )
                round_data = next(
                    item
                    for item in admin_state["rounds"]
                    if item["id"] == created_round_id
                )
                status, _ = self.request_json(
                    f"/api/admin/rounds/{created_round_id}",
                    "PUT",
                    {
                        "name": round_data["name"],
                        "dateRange": round_data["dateRange"],
                        "prizeCents": round_data["prizeCents"],
                        "status": "finished",
                    },
                    self.admin_cookie,
                )
                self.assertEqual(status, 200)
                _, finished_state = self.request_json(
                    "/api/state", cookie=self.player_cookie
                )

            final_round = finished_state["finishedRound"]
            self.assertEqual([winner["name"] for winner in final_round["winners"]], ["Desempate Alice"])
            self.assertEqual(final_round["winners"][0]["payoutCents"], 1350)
            final_standings = next(
                item
                for item in finished_state["history"]
                if item["id"] == created_round_id
            )["standings"]
            final_by_name = {item["name"]: item for item in final_standings}
            final_by_id = {item["id"]: item for item in final_standings}
            self.assertEqual(final_by_name["Desempate Alice"]["rank"], 1)
            self.assertEqual(final_by_name["Desempate Alice"]["exact"], 1)
            self.assertEqual(final_by_name["Desempate Bruno"]["rank"], 3)
            self.assertEqual(final_by_name["Desempate Bruno"]["outcomeCorrect"], 1)
            self.assertEqual(final_by_id[default_player_id]["rank"], 2)
            self.assertEqual(final_by_id[default_player_id]["outcomeCorrect"], 2)
            self.assertEqual(final_by_id[default_player_id]["positionChange"], 1)
            self.assertEqual(final_by_name["Desempate Bruno"]["positionChange"], -1)
        finally:
            if created_round_id is not None:
                with app.connect_db() as db:
                    db.execute("DELETE FROM rounds WHERE id = ?", (created_round_id,))
            if registered_ids:
                with app.connect_db() as db:
                    db.executemany(
                        "DELETE FROM users WHERE id = ?",
                        [(user_id,) for user_id in registered_ids],
                    )

    def test_competition_accumulates_rounds_and_pays_only_at_season_end(self):
        competition_id = None
        registered_id = None
        round_ids = []
        weekly_round_id = None
        previous_round_statuses = {}
        original_weekly_percentages = None
        try:
            with app.connect_db() as db:
                previous_round_statuses = {
                    row["id"]: row["status"]
                    for row in db.execute("SELECT id, status FROM rounds")
                }
                row = db.execute(
                    "SELECT value FROM app_settings WHERE key = 'weekly_payout_percentages'"
                ).fetchone()
                original_weekly_percentages = row["value"] if row else None

            status, weekly_round = self.request_json(
                "/api/admin/rounds",
                "POST",
                {
                    "name": "Bolão semanal simultâneo",
                    "dateRange": "Semana de teste",
                    "prizeCents": 100,
                },
                self.admin_cookie,
            )
            self.assertEqual(status, 201)
            weekly_round_id = weekly_round["id"]
            status, weekly_match = self.request_json(
                f"/api/admin/rounds/{weekly_round_id}/matches",
                "POST",
                {
                    "home": "Palmeiras",
                    "away": "Santos",
                    "startsAt": (
                        datetime.now(timezone.utc) + timedelta(days=3)
                    ).isoformat(),
                },
                self.admin_cookie,
            )
            self.assertEqual(status, 201)

            status, created = self.request_json(
                "/api/admin/competitions",
                "POST",
                {
                    "name": "Brasileirão",
                    "season": "2027",
                    "roundCount": 2,
                    "entryFeeCents": 1_000,
                    "payoutPercentages": [70, 30],
                },
                self.admin_cookie,
            )
            self.assertEqual(status, 201)
            competition_id = created["id"]

            status, registered = self.request_json(
                "/api/register",
                "POST",
                {
                    "adultConfirmed": True,
                    "termsAccepted": True,
                    "privacyAcknowledged": True,
                    "policyVersion": app.current_policy_document()[1],
                    "name": "Campeã da temporada",
                    "email": "campea-temporada@example.com",
                    "password": "senhaSegura123",
                    "team": "Santos",
                },
            )
            self.assertEqual(status, 200)
            registered_id = registered["user"]["id"]
            competitor_cookie = self.login(
                "campea-temporada@example.com", "senhaSegura123"
            )
            default_player_id = self.request_json(
                "/api/state", cookie=self.player_cookie
            )[1]["user"]["id"]
            rounds = (
                {
                    "name": "Rodada 1",
                    "home": "Palmeiras",
                    "away": "Santos",
                    "result": (2, 1),
                    "picks": ((2, 1), (1, 0)),
                },
                {
                    "name": "Rodada 2",
                    "home": "Flamengo",
                    "away": "Ceará",
                    "result": (0, 2),
                    "picks": ((1, 2), (0, 2)),
                },
            )
            for number, item in enumerate(rounds, start=1):
                status, round_result = self.request_json(
                    "/api/admin/rounds",
                    "POST",
                    {
                        "name": item["name"],
                        "dateRange": f"Rodada {number}",
                        "prizeCents": 100,
                        "competitionId": competition_id,
                        "competitionRoundNumber": number,
                    },
                    self.admin_cookie,
                )
                self.assertEqual(status, 201)
                round_id = round_result["id"]
                round_ids.append(round_id)
                _, weekly_state = self.request_json(
                    f"/api/state?roundId={weekly_round_id}",
                    cookie=self.player_cookie,
                )
                _, season_hidden = self.request_json(
                    f"/api/state?roundId={round_id}", cookie=self.player_cookie
                )
                self.assertEqual(weekly_state["round"]["id"], weekly_round_id)
                self.assertIn(
                    weekly_round_id,
                    [item["id"] for item in season_hidden["availableRounds"]],
                )
                if number == 2:
                    self.assertEqual(season_hidden["round"]["id"], round_id)
                    available_round_ids = [
                        item["id"] for item in season_hidden["availableRounds"]
                    ]
                    self.assertTrue(set(round_ids).issubset(available_round_ids))
                    _, previous_round_state = self.request_json(
                        f"/api/state?roundId={round_ids[0]}",
                        cookie=self.player_cookie,
                    )
                    self.assertEqual(
                        previous_round_state["round"]["id"], round_ids[0]
                    )
                    self.assertEqual(
                        previous_round_state["round"]["competitionRoundNumber"], 1
                    )
                    _, admin_state = self.request_json(
                        "/api/admin", cookie=self.admin_cookie
                    )
                    admin_rounds = {
                        item["id"]: item for item in admin_state["rounds"]
                    }
                    self.assertEqual(
                        admin_rounds[round_ids[0]]["competitionRoundNumber"], 1
                    )
                    self.assertEqual(
                        admin_rounds[round_ids[1]]["competitionRoundNumber"], 2
                    )
                    with app.connect_db() as db:
                        db.execute(
                            "UPDATE rounds SET status = 'finished' WHERE id = ?",
                            (weekly_round_id,),
                        )
                        db.execute(
                            "UPDATE rounds SET status = 'active' WHERE id = ?",
                            (round_ids[0],),
                        )
                    _, current_round_state = self.request_json(
                        "/api/state", cookie=self.player_cookie
                    )
                    self.assertEqual(current_round_state["round"]["id"], round_ids[0])
                    with app.connect_db() as db:
                        db.execute(
                            "UPDATE rounds SET status = 'finished' WHERE id = ?",
                            (round_ids[0],),
                        )
                    _, next_round_state = self.request_json(
                        "/api/state", cookie=self.player_cookie
                    )
                    self.assertEqual(next_round_state["round"]["id"], round_ids[1])
                if number == 1:
                    self.assertEqual(season_hidden["round"]["id"], weekly_round_id)
                    self.assertNotIn(
                        round_id,
                        [item["id"] for item in season_hidden["availableRounds"]],
                    )
                starts_at = (
                    datetime.now(timezone.utc) + timedelta(days=number + 1)
                ).isoformat()
                status, created_match = self.request_json(
                    f"/api/admin/rounds/{round_id}/matches",
                    "POST",
                    {
                        "home": item["home"],
                        "away": item["away"],
                        "startsAt": starts_at,
                    },
                    self.admin_cookie,
                )
                self.assertEqual(status, 201)
                match_id = created_match["id"]

                if number == 1:
                    status, unauthorized_pick = self.request_json(
                        "/api/picks",
                        "PUT",
                        {
                            "picks": [
                                {"matchId": match_id, "home": 2, "away": 1}
                            ],
                            "roundId": round_id,
                        },
                        self.player_cookie,
                    )
                    self.assertEqual(status, 403)
                    self.assertIn("inscrição confirmada", unauthorized_pick["error"])
                    for cookie in (self.player_cookie, competitor_cookie):
                        status, request = self.request_json(
                            f"/api/competitions/{competition_id}/participation",
                            "POST",
                            {},
                            cookie,
                        )
                        self.assertEqual(status, 200)
                        self.assertEqual(request["status"], "requested")
                    for user_id in (default_player_id, registered_id):
                        status, _ = self.request_json(
                            f"/api/admin/competitions/{competition_id}/participants/{user_id}",
                            "PUT",
                            {"paid": True},
                            self.admin_cookie,
                        )
                        self.assertEqual(status, 200)
                    status, deletion_error = self.request_json(
                        f"/api/admin/rounds/{round_id}",
                        "DELETE",
                        {},
                        self.admin_cookie,
                    )
                    self.assertEqual(status, 409)
                    self.assertIn("solicitações de inscrição", deletion_error["error"])
                    status, deletion_error = self.request_json(
                        f"/api/admin/competitions/{competition_id}",
                        "DELETE",
                        {},
                        self.admin_cookie,
                    )
                    self.assertEqual(status, 409)
                    self.assertIn("sem rodadas", deletion_error["error"])

                for cookie, score in zip(
                    (self.player_cookie, competitor_cookie), item["picks"]
                ):
                    status, _ = self.request_json(
                        "/api/picks",
                        "PUT",
                        {
                            "picks": [
                                {
                                    "matchId": match_id,
                                    "home": score[0],
                                    "away": score[1],
                                }
                            ],
                            "roundId": round_id,
                        },
                        cookie,
                    )
                    self.assertEqual(status, 200)
                if number == 2:
                    _, selected_round_state = self.request_json(
                        f"/api/state?roundId={round_id}",
                        cookie=self.player_cookie,
                    )
                    self.assertEqual(selected_round_state["round"]["id"], round_id)
                    self.assertEqual(
                        [
                            match["id"]
                            for match in selected_round_state["round"]["matches"]
                        ],
                        [match_id],
                    )
                if number == 1:
                    status, _ = self.request_json(
                        "/api/picks",
                        "PUT",
                        {
                            "picks": [
                                {
                                    "matchId": weekly_match["id"],
                                    "home": 3,
                                    "away": 2,
                                }
                            ],
                            "roundId": weekly_round_id,
                        },
                        self.player_cookie,
                    )
                    self.assertEqual(status, 200)
                    _, weekly_state = self.request_json(
                        f"/api/state?roundId={weekly_round_id}",
                        cookie=self.player_cookie,
                    )
                    _, competition_state = self.request_json(
                        f"/api/state?roundId={round_id}",
                        cookie=self.player_cookie,
                    )
                    weekly_pick = next(
                        match["pick"]
                        for match in weekly_state["round"]["matches"]
                        if match["id"] == weekly_match["id"]
                    )
                    competition_pick = next(
                        match["pick"]
                        for match in competition_state["round"]["matches"]
                        if match["id"] == match_id
                    )
                    self.assertEqual(weekly_pick, [3, 2])
                    self.assertEqual(competition_pick, [2, 1])
                status, error = self.request_json(
                    f"/api/admin/payments/{round_id}/{default_player_id}",
                    "PUT",
                    {"paid": True},
                    self.admin_cookie,
                )
                self.assertEqual(status, 409)
                self.assertIn("inscrição", error["error"])

                starts_at = self.advance_fixture(round_id, [match_id])
                status, _ = self.request_json(
                    f"/api/admin/matches/{match_id}",
                    "PUT",
                    {
                        "home": item["home"],
                        "away": item["away"],
                        "startsAt": starts_at,
                        "homeResult": item["result"][0],
                        "awayResult": item["result"][1],
                    },
                    self.admin_cookie,
                )
                self.assertEqual(status, 200)
                _, admin_state = self.request_json(
                    "/api/admin", cookie=self.admin_cookie
                )
                round_data = next(
                    data for data in admin_state["rounds"] if data["id"] == round_id
                )
                status, _ = self.request_json(
                    f"/api/admin/rounds/{round_id}",
                    "PUT",
                    {
                        "name": round_data["name"],
                        "dateRange": round_data["dateRange"],
                        "prizeCents": round_data["prizeCents"],
                        "status": "finished",
                    },
                    self.admin_cookie,
                )
                self.assertEqual(status, 200)
                if number == 1:
                    status, error = self.request_json(
                        f"/api/admin/competitions/{competition_id}",
                        "PUT",
                        {"status": "finished"},
                        self.admin_cookie,
                    )
                    self.assertEqual(status, 409)
                    self.assertIn("faltam 1", error["error"])

            _, before_season_end = self.request_json(
                f"/api/state?roundId={round_ids[-1]}", cookie=self.player_cookie
            )
            self.assertIsNone(before_season_end["finishedRound"])
            self.assertEqual(
                before_season_end["competition"]["standings"][0]["id"],
                registered_id,
            )
            self.assertEqual(
                before_season_end["competition"]["standings"][0]["points"], 16
            )
            self.assertEqual(
                before_season_end["competition"]["standings"][1]["points"], 15
            )
            points_by_round = {
                item["id"]: item["points"]
                for item in before_season_end["availableRounds"]
                if item["competitionId"] == competition_id
            }
            self.assertEqual(
                sum(points_by_round[round_id] for round_id in round_ids), 15
            )
            status, _ = self.request_json(
                f"/api/admin/competitions/{competition_id}",
                "PUT",
                {"status": "finished"},
                self.admin_cookie,
            )
            self.assertEqual(status, 200)

            _, season_end = self.request_json(
                f"/api/state?roundId={round_ids[-1]}", cookie=self.player_cookie
            )
            final = season_end["finishedRound"]
            self.assertTrue(final["competitionId"])
            self.assertEqual(final["userRank"], 2)
            self.assertEqual(final["userPayoutCents"], 510)
            self.assertEqual(final["poolCents"], 1_700)
            self.assertEqual(
                {
                    winner["name"]: winner["payoutCents"]
                    for winner in final["winners"]
                },
                {"Campeã da temporada": 1_190, "Rafa Torcedor": 510},
            )
            admin_state = self.request_json(
                "/api/admin", cookie=self.admin_cookie
            )[1]
            competition_rounds = [
                data
                for data in admin_state["rounds"]
                if data["id"] in round_ids
            ]
            self.assertEqual(
                sum(data["adminFeeCents"] for data in competition_rounds), 0
            )
            season_financials = next(
                item
                for item in admin_state["competitions"]
                if item["id"] == competition_id
            )
            self.assertEqual(season_financials["grossCents"], 2_000)
            self.assertEqual(season_financials["adminFeeCents"], 300)
            self.assertEqual(season_financials["prizePoolCents"], 1_700)
        finally:
            if competition_id is not None:
                with app.connect_db() as db:
                    db.execute(
                        "DELETE FROM competitions WHERE id = ?", (competition_id,)
                    )
            if registered_id is not None:
                with app.connect_db() as db:
                    db.execute("DELETE FROM users WHERE id = ?", (registered_id,))
            if round_ids:
                with app.connect_db() as db:
                    db.executemany(
                        "DELETE FROM rounds WHERE id = ?",
                        [(round_id,) for round_id in round_ids],
                    )
            if weekly_round_id is not None:
                with app.connect_db() as db:
                    db.execute("DELETE FROM rounds WHERE id = ?", (weekly_round_id,))
                    db.executemany(
                        "UPDATE rounds SET status = ? WHERE id = ?",
                        [
                            (status, round_id)
                            for round_id, status in previous_round_statuses.items()
                        ],
                    )
            if original_weekly_percentages is None:
                with app.connect_db() as db:
                    db.execute(
                        "DELETE FROM app_settings WHERE key = 'weekly_payout_percentages'"
                    )
            else:
                with app.connect_db() as db:
                    db.execute(
                        """
                        UPDATE app_settings SET value = ?
                        WHERE key = 'weekly_payout_percentages'
                        """,
                        (original_weekly_percentages,),
                    )

    def test_finished_round_announces_tied_champions_and_compares_picks(self):
        status, created_round = self.request_json(
            "/api/admin/rounds",
            "POST",
            {"name": "Final da rodada", "dateRange": "16/10", "prizeCents": 501},
            self.admin_cookie,
        )
        self.assertEqual(status, 201)
        round_id = created_round["id"]
        kickoff = (datetime.now(timezone.utc) + timedelta(days=1)).isoformat()
        matches = []
        for home, away in (("Palmeiras", "Santos"), ("Flamengo", "Ceará")):
            status, created_match = self.request_json(
                f"/api/admin/rounds/{round_id}/matches",
                "POST",
                {"home": home, "away": away, "startsAt": kickoff},
                self.admin_cookie,
            )
            self.assertEqual(status, 201)
            matches.append(created_match["id"])

        status, _ = self.request_json(
            "/api/picks",
            "PUT",
            {"picks": [{"matchId": matches[0], "home": 1, "away": 0}]},
            self.player_cookie,
        )
        self.assertEqual(status, 200)
        _, partial_pick_state = self.request_json(
            "/api/state", cookie=self.player_cookie
        )
        self.assertEqual(
            next(
                match["pick"]
                for match in partial_pick_state["round"]["matches"]
                if match["id"] == matches[0]
            ),
            [1, 0],
        )
        self.assertIsNone(
            next(
                match["pick"]
                for match in partial_pick_state["round"]["matches"]
                if match["id"] == matches[1]
            )
        )

        registered = []
        for name, email in (
            ("Campeã Alice", "alice-campea@example.com"),
            ("Campeão Bruno", "bruno-campeao@example.com"),
        ):
            status, result = self.request_json(
                "/api/register",
                "POST",
                {
                    "adultConfirmed": True,
                    "termsAccepted": True,
                    "privacyAcknowledged": True,
                    "policyVersion": app.current_policy_document()[1],
                    "name": name,
                    "email": email,
                    "password": "senhaSegura123",
                    "team": "Santos",
                    **(
                        {
                            "phone": "(11) 98888-4321",
                            "pixKey": "alice-pix@example.com",
                        }
                        if email == "alice-campea@example.com"
                        else {}
                    ),
                },
            )
            self.assertEqual(status, 200)
            registered.append(
                (result["user"]["id"], self.login(email, "senhaSegura123"))
            )

        picks_by_user = [
            (self.player_cookie, [(2, 0), (0, 1)]),
            (registered[0][1], [(2, 1), (0, 1)]),
            (registered[1][1], [(2, 1), (2, 2)]),
        ]
        for cookie, scores in picks_by_user:
            status, _ = self.request_json(
                "/api/picks",
                "PUT",
                {
                    "picks": [
                        {"matchId": match_id, "home": score[0], "away": score[1]}
                        for match_id, score in zip(matches, scores)
                    ]
                },
                cookie,
            )
            self.assertEqual(status, 200)

        player_id = self.request_json("/api/state", cookie=self.player_cookie)[1]["user"]["id"]
        for user_id in (player_id, *(user_id for user_id, _ in registered)):
            status, _ = self.request_json(
                f"/api/admin/payments/{round_id}/{user_id}",
                "PUT",
                {"paid": True},
                self.admin_cookie,
            )
            self.assertEqual(status, 200)

        kickoff = self.advance_fixture(round_id)
        for match_id, home_result, away_result in (
            (matches[0], 2, 1),
            (matches[1], None, None),
        ):
            status, _ = self.request_json(
                f"/api/admin/matches/{match_id}",
                "PUT",
                {
                    "home": "Palmeiras" if match_id == matches[0] else "Flamengo",
                    "away": "Santos" if match_id == matches[0] else "Ceará",
                    "startsAt": kickoff,
                    "homeResult": home_result,
                    "awayResult": away_result,
                },
                self.admin_cookie,
            )
            self.assertEqual(status, 200)

        _, admin_state = self.request_json("/api/admin", cookie=self.admin_cookie)
        round_data = next(item for item in admin_state["rounds"] if item["id"] == round_id)
        status, _ = self.request_json(
            f"/api/admin/rounds/{round_id}",
            "PUT",
            {
                "name": round_data["name"],
                "dateRange": round_data["dateRange"],
                "prizeCents": round_data["prizeCents"],
                "status": "finished",
            },
            self.admin_cookie,
        )
        self.assertEqual(status, 200)
        _, incomplete_state = self.request_json("/api/state", cookie=self.player_cookie)
        self.assertIsNone(incomplete_state["finishedRound"])
        status, _ = self.request_json(
            f"/api/admin/payouts/{round_id}/{registered[0][0]}",
            "PUT",
            {"paid": True},
            self.admin_cookie,
        )
        self.assertEqual(status, 409)

        status, _ = self.request_json(
            f"/api/admin/matches/{matches[1]}",
            "PUT",
            {
                "home": "Flamengo",
                "away": "Ceará",
                "startsAt": kickoff,
                "homeResult": 1,
                "awayResult": 0,
            },
            self.admin_cookie,
        )
        self.assertEqual(status, 200)

        _, player_state = self.request_json("/api/state", cookie=self.player_cookie)
        final_round = player_state["finishedRound"]
        self.assertFalse(final_round["isWinner"])
        self.assertEqual(final_round["userRank"], 3)
        self.assertEqual(final_round["userPoints"], 5)
        self.assertEqual(final_round["userExact"], 0)
        self.assertEqual(final_round["poolCents"], 1353)
        self.assertEqual(
            [winner["name"] for winner in final_round["winners"]],
            ["Campeã Alice", "Campeão Bruno"],
        )
        self.assertEqual(
            [winner["payoutCents"] for winner in final_round["winners"]],
            [677, 676],
        )
        history_round = next(
            item for item in player_state["history"] if item["id"] == round_id
        )
        history_match = next(
            item for item in history_round["matches"] if item["id"] == matches[0]
        )
        self.assertEqual(history_match["pick"], [2, 0])
        self.assertEqual(history_match["pickPoints"], 5)
        self.assertEqual(
            {item["userId"] for item in history_match["otherPicks"]},
            {user_id for user_id, _ in registered},
        )
        self.assertEqual(
            {tuple(item["pick"]) for item in history_match["otherPicks"]},
            {(2, 1)},
        )
        champion_ranks = {
            entry["name"]: entry["rank"]
            for entry in history_round["standings"]
            if entry["name"] in ("Campeã Alice", "Campeão Bruno")
        }
        self.assertEqual(
            champion_ranks,
            {"Campeã Alice": 1, "Campeão Bruno": 1},
        )
        self.assertIsNone(final_round["userVerificationCode"])
        _, admin_state = self.request_json("/api/admin", cookie=self.admin_cookie)
        admin_round = next(
            item for item in admin_state["rounds"] if item["id"] == round_id
        )
        self.assertEqual(
            [item["name"] for item in admin_round["championCodes"]],
            ["Campeã Alice", "Campeão Bruno"],
        )
        alice_admin_details = next(
            item for item in admin_round["championCodes"]
            if item["name"] == "Campeã Alice"
        )
        self.assertEqual(alice_admin_details["phone"], "(11) 98888-4321")
        self.assertEqual(alice_admin_details["pixKey"], "alice-pix@example.com")
        player_winner_details = next(
            item for item in final_round["winners"]
            if item["name"] == "Campeã Alice"
        )
        self.assertNotIn("phone", player_winner_details)
        self.assertNotIn("pixKey", player_winner_details)
        self.assertNotIn("phone", admin_state["members"][0])
        self.assertTrue(
            all(
                re.fullmatch(r"(?:[0-9A-F]{4}-){2}[0-9A-F]{4}", item["code"])
                for item in admin_round["championCodes"]
            )
        )
        self.assertEqual(final_round["matches"][0]["homeResult"], 2)
        self.assertEqual(final_round["matches"][0]["winnerPicks"][0]["pick"], [2, 1])
        self.assertTrue(final_round["matches"][0]["winnerPicks"][0]["exact"])
        self.assertEqual(final_round["matches"][1]["userPick"], [0, 1])

        for (user_id, cookie), expected_payout in zip(registered, (677, 676)):
            _, winner_state = self.request_json("/api/state", cookie=cookie)
            winner_summary = winner_state["finishedRound"]
            self.assertTrue(winner_summary["isWinner"])
            self.assertEqual(winner_summary["userRank"], 1)
            winner_code = winner_summary["userVerificationCode"]
            self.assertRegex(winner_code, r"^(?:[0-9A-F]{4}-){2}[0-9A-F]{4}$")
            admin_code = next(
                item["code"] for item in admin_round["championCodes"]
                if item["userId"] == user_id
            )
            self.assertEqual(winner_code, admin_code)
            self.assertEqual(winner_summary["userPayoutCents"], expected_payout)
            self.assertEqual(winner_summary["userExact"], 1)
            self.assertEqual(winner_summary["matches"][0]["userPoints"], 10)
            self.assertEqual(winner_summary["matches"][1]["userPoints"], 0)

        status, error = self.request_json(
            f"/api/admin/payouts/{round_id}/{player_id}",
            "PUT",
            {"paid": True},
            self.admin_cookie,
        )
        self.assertEqual(status, 409)
        self.assertIn("campeão", error["error"])

        winner_id, _ = registered[0]
        status, _ = self.request_json(
            f"/api/admin/payouts/{round_id}/{winner_id}",
            "PUT",
            {"paid": True},
            self.admin_cookie,
        )
        self.assertEqual(status, 200)
        _, updated_admin_state = self.request_json("/api/admin", cookie=self.admin_cookie)
        updated_admin_round = next(
            item for item in updated_admin_state["rounds"] if item["id"] == round_id
        )
        self.assertEqual(updated_admin_round["paidOutCents"], 677)
        self.assertEqual(updated_admin_state["totalPaidOutCents"], 677)
        paid_champion = next(
            item for item in updated_admin_round["payoutWinners"]
            if item["userId"] == winner_id
        )
        self.assertEqual(paid_champion["paidCents"], 677)
        self.assertIsNotNone(paid_champion["paidAt"])

        _, public_history = self.request_json("/api/state", cookie=self.player_cookie)
        public_round = next(
            item for item in public_history["history"] if item["id"] == round_id
        )
        self.assertEqual(public_round["paidOutCents"], 677)
        self.assertEqual(
            public_round["payouts"],
            [{"userId": winner_id, "name": "Campeã Alice", "amountCents": 677}],
        )
        self.assertEqual(public_history["summary"]["totalPayoutCents"], 677)

        status, _ = self.request_json(
            f"/api/admin/payouts/{round_id}/{winner_id}",
            "PUT",
            {"paid": False},
            self.admin_cookie,
        )
        self.assertEqual(status, 200)
        _, unpaid_admin_state = self.request_json("/api/admin", cookie=self.admin_cookie)
        unpaid_round = next(
            item for item in unpaid_admin_state["rounds"] if item["id"] == round_id
        )
        self.assertEqual(unpaid_round["paidOutCents"], 0)
        self.assertEqual(unpaid_admin_state["totalPaidOutCents"], 0)

        status, next_round = self.request_json(
            "/api/admin/rounds",
            "POST",
            {"name": "Próxima rodada", "dateRange": "17/10", "prizeCents": 500},
            self.admin_cookie,
        )
        self.assertEqual(status, 201)
        _, state_after_new_round = self.request_json(
            "/api/state", cookie=self.player_cookie
        )
        self.assertEqual(state_after_new_round["round"]["id"], next_round["id"])
        self.assertFalse(state_after_new_round["round"]["paymentPaid"])
        self.assertIsNone(state_after_new_round["finishedRound"])

    def test_admin_can_delete_round_and_cascade_its_matches_and_picks(self):
        _, round_data = self.request_json(
            "/api/admin/rounds",
            "POST",
            {"name": "Rodada para excluir", "dateRange": "Teste", "prizeCents": 500},
            self.admin_cookie,
        )
        _, match_data = self.request_json(
            f"/api/admin/rounds/{round_data['id']}/matches",
            "POST",
            {
                "home": "Palmeiras",
                "away": "Santos",
                "startsAt": (datetime.now(timezone.utc) + timedelta(days=2)).isoformat(),
            },
            self.admin_cookie,
        )
        _, _ = self.request_json(
            "/api/picks",
            "PUT",
            {"picks": [{"matchId": match_data["id"], "home": 1, "away": 0}]},
            self.player_cookie,
        )
        status, _ = self.request_json(
            f"/api/admin/rounds/{round_data['id']}",
            "DELETE",
            cookie=self.admin_cookie,
        )
        self.assertEqual(status, 200)
        with app.connect_db() as db:
            self.assertIsNone(db.execute("SELECT id FROM matches WHERE id = ?", (match_data["id"],)).fetchone())
            self.assertIsNone(db.execute("SELECT match_id FROM picks WHERE match_id = ?", (match_data["id"],)).fetchone())
        self.assertTrue(self.request_json("/api/state", cookie=self.player_cookie)[1]["round"]["id"])
        for round_item in self.request_json("/api/admin", cookie=self.admin_cookie)[1]["rounds"]:
            status, _ = self.request_json(
                f"/api/admin/rounds/{round_item['id']}",
                "DELETE",
                cookie=self.admin_cookie,
            )
            # Paid rounds must be preserved by the API. Only isolated fixture
            # teardown may clear their records to test the empty-database state.
            if status == 409:
                with app.connect_db() as db:
                    db.execute("DELETE FROM wallet_transactions WHERE reference_key LIKE ? OR reference_key LIKE ?",(f"entry:round:{round_item['id']}:%",f"prize:{round_item['id']}:%"))
                    db.execute("DELETE FROM rounds WHERE id=?",(round_item["id"],))
            else:
                self.assertEqual(status, 200)
        _, empty_state = self.request_json("/api/state", cookie=self.player_cookie)
        self.assertIsNone(empty_state["round"]["id"])
        self.assertEqual(empty_state["round"]["matches"], [])
        app.init_database()
        _, after_restart = self.request_json("/api/admin", cookie=self.admin_cookie)
        self.assertEqual(after_restart["rounds"], [])

    def test_admin_can_manage_tournaments_and_associate_them_with_matches(self):
        status, created_tournament = self.request_json(
            "/api/admin/tournaments",
            "POST",
            {"name": "Copa de Teste"},
            self.admin_cookie,
        )
        self.assertEqual(status, 201)
        tournament_id = created_tournament["id"]
        round_id = None
        try:
            status, admin_state = self.request_json(
                "/api/admin", cookie=self.admin_cookie
            )
            self.assertEqual(status, 200)
            self.assertIn(
                {"id": tournament_id, "name": "Copa de Teste"},
                admin_state["tournaments"],
            )
            status, _ = self.request_json(
                "/api/admin/tournaments",
                "POST",
                {"name": "copa de teste"},
                self.admin_cookie,
            )
            self.assertEqual(status, 409)

            _, round_data = self.request_json(
                "/api/admin/rounds",
                "POST",
                {"name": "Rodada do torneio", "dateRange": "Teste", "prizeCents": 500},
                self.admin_cookie,
            )
            round_id = round_data["id"]
            status, _ = self.request_json(
                f"/api/admin/rounds/{round_id}/matches",
                "POST",
                {
                    "home": "Palmeiras",
                    "away": "Santos",
                    "startsAt": (datetime.now(timezone.utc) + timedelta(days=5)).isoformat(),
                },
                self.admin_cookie,
            )
            self.assertEqual(status, 400)
            status, match_data = self.request_json(
                f"/api/admin/rounds/{round_id}/matches",
                "POST",
                {
                    "home": "Palmeiras",
                    "away": "Santos",
                    "startsAt": (datetime.now(timezone.utc) + timedelta(days=5)).isoformat(),
                    "tournamentId": tournament_id,
                },
                self.admin_cookie,
            )
            self.assertEqual(status, 201)
            match_id = match_data["id"]

            _, admin_state = self.request_json("/api/admin", cookie=self.admin_cookie)
            saved_match = next(
                match
                for round_item in admin_state["rounds"]
                for match in round_item["matches"]
                if match["id"] == match_id
            )
            self.assertEqual(saved_match["tournament"], "Copa de Teste")
            self.assertEqual(saved_match["tournamentId"], tournament_id)

            status, _ = self.request_json(
                f"/api/admin/matches/{match_id}",
                "PUT",
                {
                    "home": "Palmeiras",
                    "away": "Santos",
                    "startsAt": (datetime.now(timezone.utc) - timedelta(minutes=5)).isoformat(),
                    "homeResult": 2,
                    "awayResult": 1,
                    "tournamentId": tournament_id,
                },
                self.admin_cookie,
            )
            self.assertEqual(status, 200)
            _, player_state = self.request_json("/api/state", cookie=self.player_cookie)
            self.assertEqual(
                player_state["round"]["matches"][0]["tournament"],
                "Copa de Teste",
            )

            status, _ = self.request_json(
                f"/api/admin/tournaments/{tournament_id}",
                "PUT",
                {"name": "Copa Atualizada"},
                self.admin_cookie,
            )
            self.assertEqual(status, 200)
            _, admin_state = self.request_json("/api/admin", cookie=self.admin_cookie)
            saved_match = next(
                match
                for round_item in admin_state["rounds"]
                for match in round_item["matches"]
                if match["id"] == match_id
            )
            self.assertEqual(saved_match["tournament"], "Copa Atualizada")

            status, _ = self.request_json(
                f"/api/admin/tournaments/{tournament_id}",
                "DELETE",
                cookie=self.admin_cookie,
            )
            self.assertEqual(status, 200)
            with app.connect_db() as db:
                saved_match = db.execute(
                    "SELECT tournament_id FROM matches WHERE id = ?", (match_id,)
                ).fetchone()
                self.assertIsNone(saved_match["tournament_id"])
                self.assertIsNotNone(
                    db.execute("SELECT id FROM matches WHERE id = ?", (match_id,)).fetchone()
                )
        finally:
            with app.connect_db() as db:
                db.execute("DELETE FROM tournaments WHERE id = ?", (tournament_id,))
                if round_id is not None:
                    db.execute("DELETE FROM rounds WHERE id = ?", (round_id,))

    def test_sqlite_migrates_existing_matches_without_losing_them(self):
        legacy_path = Path(self.temp_dir.name) / "legacy.sqlite3"
        legacy_connection = sqlite3.connect(legacy_path)
        try:
            legacy_connection.executescript(
                """
                CREATE TABLE users (
                    id INTEGER PRIMARY KEY,
                    name TEXT NOT NULL,
                    email TEXT NOT NULL UNIQUE,
                    password_hash TEXT NOT NULL,
                    team TEXT NOT NULL,
                    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
                );
                INSERT INTO users(id, name, email, password_hash, team)
                VALUES (51, 'Jogador legado', 'legado@example.com', 'hash', 'Palmeiras');
                CREATE TABLE rounds (
                    id INTEGER PRIMARY KEY,
                    name TEXT NOT NULL,
                    date_range TEXT NOT NULL,
                    status TEXT NOT NULL,
                    prize_cents INTEGER NOT NULL DEFAULT 500
                );
                INSERT INTO rounds VALUES (71, 'Legada', 'Teste', 'active', 500);
                CREATE TABLE matches (
                    id INTEGER PRIMARY KEY,
                    round_id INTEGER NOT NULL,
                    starts_at TEXT NOT NULL,
                    home_team TEXT NOT NULL,
                    away_team TEXT NOT NULL,
                    home_result INTEGER,
                    away_result INTEGER
                );
                INSERT INTO matches VALUES
                    (91, 71, '2030-01-01T12:00:00+00:00', 'Palmeiras', 'Santos', NULL, NULL);
                CREATE TABLE push_subscriptions (
                    id INTEGER PRIMARY KEY,
                    endpoint TEXT NOT NULL
                );
                INSERT INTO push_subscriptions VALUES (1, 'https://example.com/push');
                CREATE TABLE push_deliveries (
                    id INTEGER PRIMARY KEY,
                    subscription_id INTEGER NOT NULL
                );
                INSERT INTO push_deliveries VALUES (1, 1);
                """
            )
        finally:
            legacy_connection.close()

        original_path = app.DB_PATH
        app.DB_PATH = legacy_path
        try:
            app.init_database()
            with app.connect_db() as db:
                match = db.execute(
                    "SELECT id, round_id, tournament_id, is_final "
                    "FROM matches WHERE id = 91"
                ).fetchone()
                self.assertEqual(match["round_id"], 71)
                self.assertIsNone(match["tournament_id"])
                self.assertFalse(match["is_final"])
                self.assertEqual(
                    db.execute(
                        "SELECT scoring_version FROM rounds WHERE id = 71"
                    ).fetchone()["scoring_version"],
                    app.LEGACY_SCORING_VERSION,
                )
                user = db.execute(
                    "SELECT id, phone, pix_key FROM users WHERE id = 51"
                ).fetchone()
                self.assertIsNone(user["phone"])
                self.assertIsNone(user["pix_key"])
                self.assertEqual(
                    db.execute(
                        "SELECT endpoint FROM push_subscriptions WHERE id = 1"
                    ).fetchone()["endpoint"],
                    "https://example.com/push",
                )
                self.assertEqual(
                    db.execute(
                        "SELECT subscription_id FROM push_deliveries WHERE id = 1"
                    ).fetchone()["subscription_id"],
                    1,
                )
        finally:
            app.DB_PATH = original_path


    def test_insufficient_wallet_blocks_participation_and_admin_can_see_all_balances(self):
        status, registered = self.request_json(
            "/api/register",
            "POST",
            {
                "adultConfirmed": True,
                "termsAccepted": True,
                "privacyAcknowledged": True,
                "policyVersion": app.current_policy_document()[1],
                "name": "Sem saldo",
                "email": "sem-saldo-participacao@example.com",
                "password": "senhaSegura123",
                "team": "Santos",
            },
        )
        self.assertEqual(status, 200)
        user_id = registered["user"]["id"]
        player_cookie = self.login("sem-saldo-participacao@example.com", "senhaSegura123")
        with app.connect_db() as db:
            db.execute("DELETE FROM wallet_transactions WHERE user_id = ?", (user_id,))

        status, weekly = self.request_json(
            "/api/admin/rounds",
            "POST",
            {"name": "Sem saldo semanal", "dateRange": "Teste", "prizeCents": 500},
            self.admin_cookie,
        )
        self.assertEqual(status, 201)
        round_id = weekly["id"]
        status, match = self.request_json(
            f"/api/admin/rounds/{round_id}/matches",
            "POST",
            {
                "home": "Palmeiras",
                "away": "Santos",
                "startsAt": (datetime.now(timezone.utc) + timedelta(days=2)).isoformat(),
            },
            self.admin_cookie,
        )
        self.assertEqual(status, 201)

        status, error = self.request_json(
            "/api/boost",
            "PUT",
            {"roundId": round_id, "matchId": match["id"]},
            player_cookie,
        )
        self.assertEqual(status, 409)
        self.assertIn("Saldo insuficiente", error["error"])

        status, error = self.request_json(
            "/api/picks",
            "PUT",
            {"picks": [{"matchId": match["id"], "home": 1, "away": 0}]},
            player_cookie,
        )
        self.assertEqual(status, 409)
        self.assertIn("Saldo insuficiente", error["error"])
        status, error = self.request_json(
            f"/api/admin/payments/{round_id}/{user_id}",
            "PUT",
            {"paid": True},
            self.admin_cookie,
        )
        self.assertEqual(status, 409)
        self.assertIn("saldo insuficiente", error["error"].lower())
        with app.connect_db() as db:
            self.assertIsNone(db.execute(
                "SELECT 1 FROM payments WHERE round_id = ? AND user_id = ? AND paid = 1",
                (round_id, user_id),
            ).fetchone())
            self.assertEqual(app.wallet_balance_cents(db, user_id), 0)

        status, competition = self.request_json(
            "/api/admin/competitions",
            "POST",
            {"name": "Torneio sem saldo", "season": "2027", "roundCount": 1, "entryFeeCents": 1000, "payoutPercentages": [100]},
            self.admin_cookie,
        )
        self.assertEqual(status, 201)
        competition_id = competition["id"]
        status, error = self.request_json(
            f"/api/competitions/{competition_id}/participation",
            "POST",
            {},
            player_cookie,
        )
        self.assertEqual(status, 409)
        self.assertIn("Saldo insuficiente", error["error"])
        with app.connect_db() as db:
            self.assertIsNone(db.execute(
                "SELECT 1 FROM competition_participants WHERE competition_id = ? AND user_id = ?",
                (competition_id, user_id),
            ).fetchone())
            db.execute(
                "INSERT INTO competition_participants(competition_id, user_id, paid) VALUES (?, ?, 0)",
                (competition_id, user_id),
            )
        status, error = self.request_json(
            f"/api/admin/competitions/{competition_id}/participants/{user_id}",
            "PUT",
            {"paid": True},
            self.admin_cookie,
        )
        self.assertEqual(status, 409)
        self.assertIn("saldo insuficiente", error["error"].lower())
        with app.connect_db() as db:
            pending = db.execute(
                "SELECT paid FROM competition_participants WHERE competition_id = ? AND user_id = ?",
                (competition_id, user_id),
            ).fetchone()
            self.assertEqual(pending["paid"], 0)

        _, admin_state = self.request_json("/api/admin", cookie=self.admin_cookie)
        admin_member = next(item for item in admin_state["members"] if item["id"] == user_id)
        self.assertEqual(admin_member["wallet_balance_cents"], 0)
        self.assertIs(type(admin_member["wallet_balance_cents"]), int)

        self.credit_test_wallet(user_id, 500)
        _, updated_admin_state = self.request_json("/api/admin", cookie=self.admin_cookie)
        updated_member = next(item for item in updated_admin_state["members"] if item["id"] == user_id)
        self.assertEqual(updated_member["wallet_balance_cents"], 500)
        self.assertIs(type(updated_member["wallet_balance_cents"]), int)
        status, _ = self.request_json(
            f"/api/admin/payments/{round_id}/{user_id}",
            "PUT",
            {"paid": True},
            self.admin_cookie,
        )
        self.assertEqual(status, 200)
        with app.connect_db() as db:
            self.assertEqual(app.wallet_balance_cents(db, user_id), 0)

    def test_wallet_entry_debit_is_idempotent_and_never_overdraws(self):
        with app.connect_db() as db:
            player = db.execute(
                "SELECT id FROM users WHERE email = ?", ("torcedor@futscores.com",)
            ).fetchone()
            user_id = int(player["id"])
            db.execute("DELETE FROM wallet_transactions WHERE user_id = ?", (user_id,))
            db.execute(
                "INSERT INTO wallet_transactions(user_id, amount_cents, kind, description, reference_key) "
                "VALUES (?, 1000, 'manual_credit', 'Crédito de teste', ?)",
                (user_id, "test-entry-credit"),
            )
        with app.connect_db() as db:
            self.assertTrue(app.debit_wallet_for_entry(
                db, user_id, 500, "test-entry:round:1", "Inscrição de teste", None
            ))
        with app.connect_db() as db:
            self.assertTrue(app.debit_wallet_for_entry(
                db, user_id, 500, "test-entry:round:1", "Inscrição de teste", None
            ))
            self.assertEqual(app.wallet_balance_cents(db, user_id), 500)
            self.assertEqual(db.execute(
                "SELECT COUNT(*) AS total FROM wallet_transactions WHERE reference_key = ?",
                ("test-entry:round:1",),
            ).fetchone()["total"], 1)

        with app.connect_db() as db:
            self.assertFalse(app.debit_wallet_for_entry(
                db, user_id, 600, "test-entry:round:2", "Inscrição de teste", None
            ))
            self.assertEqual(app.wallet_balance_cents(db, user_id), 500)


if __name__ == "__main__":
    unittest.main()
