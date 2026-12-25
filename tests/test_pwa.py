"""Public install assets and routing are independent of Neon."""
import json
import struct
import threading
import unittest
from http.server import ThreadingHTTPServer
from pathlib import Path
from unittest.mock import patch
from urllib.error import HTTPError
from urllib.request import urlopen
from urllib.parse import urlencode

from api import index

ROOT = Path(__file__).resolve().parents[1]


class PWATests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.init = patch.object(index, "init_database", side_effect=AssertionError("PWA cannot require database"))
        cls.init_mock = cls.init.start()
        cls.server = ThreadingHTTPServer(("127.0.0.1", 0), index.handler)
        cls.thread = threading.Thread(target=cls.server.serve_forever, daemon=True)
        cls.thread.start()
        cls.url = f"http://127.0.0.1:{cls.server.server_port}"

    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown()
        cls.server.server_close()
        cls.thread.join()
        cls.init.stop()

    def get(self, path, rewrite=False):
        if rewrite:
            route, _, query = path.partition("?")
            path = "/api/index?" + urlencode({"_route":route}) + ("&" + query if query else "")
        try:
            res = urlopen(self.url + path, timeout=5)
        except HTTPError as exc:
            res = exc
        with res:
            return res.status, res.headers, res.read()

    def test_manifest_and_root_worker_through_vercel_rewrite(self):
        status, headers, body = self.get("/manifest.webmanifest", True)
        self.assertEqual(status, 200)
        self.assertIn("application/manifest+json", headers["Content-Type"])
        self.assertIn("no-cache", headers["Cache-Control"])
        manifest = json.loads(body)
        self.assertEqual(manifest["scope"], "/")
        self.assertEqual(manifest["start_url"], "/")
        self.assertEqual(manifest["display"], "standalone")
        self.assertEqual(manifest["id"], "/")
        self.assertEqual(manifest["lang"], "pt-BR")
        self.assertNotIn("orientation", manifest)
        self.assertEqual({(i["sizes"],i["purpose"]) for i in manifest["icons"]},
                         {("192x192","any"),("512x512","any"),("512x512","maskable")})
        for icon in manifest["icons"]:
            status, headers, png = self.get(icon["src"], True)
            self.assertEqual(status, 200)
            self.assertEqual(headers["Content-Type"], "image/png")
            self.assertEqual(png[:8], b"\x89PNG\r\n\x1a\n")
            self.assertEqual(struct.unpack(">II", png[16:24]), tuple(map(int,icon["sizes"].split("x"))))
            if icon["purpose"] == "maskable":
                self.assertEqual(png[25], 2)  # opaque RGB, safe padded maskable icon
        status, headers, body = self.get("/sw.js", True)
        self.assertEqual(status, 200)
        self.assertIn("javascript", headers["Content-Type"])
        self.assertEqual(headers["Service-Worker-Allowed"], "/")
        self.assertEqual(headers["Cache-Control"], "no-store")
        self.assertNotIn("Set-Cookie", headers)
        self.assertIn(b'url.pathname.startsWith("/api/")', body)
        self.init_mock.assert_not_called()

    def test_html_preserves_existing_policy_and_application_script(self):
        status, headers, body = self.get("/", True)
        self.assertEqual(status, 200)
        self.assertIn(b'<link rel="manifest" href="/manifest.webmanifest">', body)
        self.assertIn(b'content="FUTSCORES"', body)
        self.assertIn(b'/static/app.js?v=settlement-v99', body)
        self.assertIn(b'/static/style.css?v=notifications-support-v96', body)
        self.assertIn(b'/static/pwa.js?v=pwa-v1', body)
        self.assertIn(b'id="pwa-install-dialog"', body)
        self.assertIn(b'id="push-settings-dialog"', body)
        self.assertIn(b'/static/push.js?v=push-v2', body)
        self.assertIn(b'id="app"', body)
        self.assertIn(b'id="toast-region"', body)
        self.assertNotIn(b"{{POLICY_VERSION}}", body)
        self.assertEqual(headers["Cache-Control"], "no-store")
        self.assertIn("script-src 'self'", headers["Content-Security-Policy"])
        for asset in ("/static/pwa.js?v=pwa-v1", "/static/pwa.css?v=pwa-v1",
                      "/static/pwa-icon-180.png", "/static/SofascoreSans-Bold.ttf", "/static/push.js?v=push-v2", "/static/push.css?v=push-v1"):
            self.assertEqual(self.get(asset, True)[0], 200, asset)
        self.init_mock.assert_not_called()

    def test_offline_screen_is_neutral_and_not_a_cached_live_document(self):
        status, headers, body = self.get("/pwa-offline", True)
        self.assertEqual(status, 200)
        self.assertIn(b"sem conex", body)
        self.assertIn(b"data-pwa-retry", body)
        self.assertNotIn(b"/static/app.js", body)
        self.assertNotIn(b"id=\"app\"", body)
        self.assertNotIn("Set-Cookie", headers)
        self.assertEqual(self.get("/static/pwa-sw.js", True)[0], 404)
        self.assertEqual(self.get("/static/../app.py", True)[0], 404)
        self.init_mock.assert_not_called()


if __name__ == "__main__":
    unittest.main()
