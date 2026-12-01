import http.client
import json
import os
import threading
import unittest
from http.server import ThreadingHTTPServer
from unittest.mock import patch

from common import ROOT, load_mod

server = load_mod("server", subdir=".")


class ServerTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.httpd = ThreadingHTTPServer(("127.0.0.1", 0), server.H)
        cls.port = cls.httpd.server_address[1]
        cls.thread = threading.Thread(target=cls.httpd.serve_forever, daemon=True)
        cls.thread.start()

    @classmethod
    def tearDownClass(cls):
        cls.httpd.shutdown()
        cls.httpd.server_close()

    def request(self, method, path, body=None, headers=None):
        conn = http.client.HTTPConnection("127.0.0.1", self.port, timeout=5)
        data = json.dumps(body or {}).encode() if body is not None else None
        h = {"Content-Type": "application/json"}
        h.update(headers or {})
        conn.request(method, path, body=data, headers=h)
        res = conn.getresponse()
        raw = res.read()
        conn.close()
        if not raw:
            return res.status, {}
        if "json" in (res.getheader("Content-Type") or ""):
            return res.status, json.loads(raw)
        return res.status, raw.decode("utf-8", "replace")

    def test_routes_exist(self):
        self.assertEqual(set(server.ROUTES), {"/api/ai", "/api/edupage", "/api/photo"})
        for name in server.ROUTES.values():
            self.assertTrue((ROOT / "api" / (name + ".py")).exists())

    def test_health_and_index(self):
        self.assertEqual(self.request("GET", "/health"), (200, {"ok": True}))
        status, _ = self.request("GET", "/")
        self.assertEqual(status, 200)

    def test_api_requires_password(self):
        with patch.dict(os.environ, {}, clear=True):
            for path in server.ROUTES:
                status, obj = self.request("POST", path, {})
                self.assertEqual(status, 500, path)
                self.assertIn("APP_PASSWORD", obj["error"])

    def test_unknown_route(self):
        self.assertEqual(self.request("POST", "/api/nope", {})[0], 404)


if __name__ == "__main__":
    unittest.main()
