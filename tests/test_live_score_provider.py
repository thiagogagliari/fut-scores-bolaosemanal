import json
import os
import unittest
from unittest.mock import patch

import app


class ApiFootballProviderTests(unittest.TestCase):
    def setUp(self):
        app.LIVE_SCORE_CACHE.clear()
        self.previous_key = os.environ.get("APIFOOTBALL_WIDGET_KEY")
        os.environ["APIFOOTBALL_WIDGET_KEY"] = "test-widget-key"

    def tearDown(self):
        if self.previous_key is None:
            os.environ.pop("APIFOOTBALL_WIDGET_KEY", None)
        else:
            os.environ["APIFOOTBALL_WIDGET_KEY"] = self.previous_key

    def response(self, payload):
        class FakeResponse:
            def __enter__(self):
                return self

            def __exit__(self, *_args):
                return False

            def read(self):
                return json.dumps(payload).encode("utf-8")

        return FakeResponse()

    @patch("app.urlopen")
    def test_maps_live_match_score_and_clock(self, urlopen):
        urlopen.return_value = self.response([{
            "match_id": "17528425",
            "match_hometeam_score": "1",
            "match_awayteam_score": "0",
            "match_status": "32",
            "match_date": "2026-12-17",
            "match_time": "10:00",
        }])
        result = app.fetch_apifootball_event("17528425")
        self.assertEqual(result["homeScore"], 1)
        self.assertEqual(result["awayScore"], 0)
        self.assertEqual(result["statusType"], "inprogress")
        self.assertEqual(result["clockLabel"], "32'")
        request = urlopen.call_args.args[0]
        self.assertIn("Widgetkey=test-widget-key", request.full_url)

    @patch("app.urlopen")
    def test_maps_halftime_and_finished_statuses(self, urlopen):
        urlopen.return_value = self.response([{
            "match_id": "10", "match_hometeam_score": "0",
            "match_awayteam_score": "0", "match_status": "Half Time",
        }])
        self.assertEqual(app.fetch_apifootball_event("10")["clockLabel"], "Intervalo")
        urlopen.return_value = self.response([{
            "match_id": "10", "match_hometeam_score": "2",
            "match_awayteam_score": "1", "match_status": "Finished",
        }])
        result = app.fetch_apifootball_event("10")
        self.assertEqual(result["statusType"], "finished")
        self.assertEqual(result["clockLabel"], "Finalizado")

    def test_requires_server_side_widget_key(self):
        os.environ.pop("APIFOOTBALL_WIDGET_KEY", None)
        with self.assertRaisesRegex(RuntimeError, "não configurada"):
            app.fetch_apifootball_event("10")

    def test_rejects_invalid_event_id(self):
        with self.assertRaises(ValueError):
            app.fetch_apifootball_event("abc")


if __name__ == "__main__":
    unittest.main()
