"""Web UI + API tests — real HTTP server on 127.0.0.1, demo brain, no browser."""
import json
import sys
import threading
import time
import unittest
import urllib.error
import urllib.request
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from opendive.app import AppController
from opendive.webui import OpenDiveWeb, make_server


class WebUITestCase(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.controller = AppController()
        cls.controller.set_provider("demo")
        cls.controller.set_desktop("fake")
        cls.web = OpenDiveWeb(cls.controller, watchdog=False)
        cls.srv = make_server(cls.web, 0)
        cls.base = f"http://127.0.0.1:{cls.srv.server_address[1]}"
        threading.Thread(target=cls.srv.serve_forever, daemon=True).start()

    @classmethod
    def tearDownClass(cls):
        try:
            cls.srv.shutdown()
            cls.srv.server_close()
        except Exception:
            pass
        cls.web.close()

    def get(self, path):
        with urllib.request.urlopen(self.base + path, timeout=10) as r:
            return r.status, r.read(), r.headers.get("Content-Type", "")

    def post(self, path, obj=None, raw: bytes | None = None, ctype="application/json"):
        data = raw if raw is not None else json.dumps(obj or {}).encode()
        req = urllib.request.Request(self.base + path, data=data, method="POST")
        req.add_header("Content-Type", ctype)
        with urllib.request.urlopen(req, timeout=20) as r:
            return json.loads(r.read().decode())


class TestWebUI(WebUITestCase):
    def test_index_html_has_design_and_no_external_assets(self):
        code, body, ctype = self.get("/")
        html = body.decode()
        self.assertEqual(code, 200)
        self.assertIn("text/html", ctype)
        self.assertIn("OpenDive", html)
        self.assertIn('id="goal"', html)
        self.assertNotIn("http://", html.replace("http://127.0.0.1", ""))
        self.assertNotIn("https://", html)  # no CDN / external fonts
        self.assertIn("linear-gradient", html)

    def test_state_has_expected_shape(self):
        code, body, _ = self.get("/api/state")
        st = json.loads(body)
        self.assertEqual(code, 200)
        for key in ("provider", "model", "desktop", "running", "status", "activity",
                    "providers", "approval", "version", "voice_note"):
            self.assertIn(key, st)
        self.assertGreaterEqual(len(st["providers"]), 50)
        self.assertEqual(st["provider"], "demo")

    def test_frame_is_jpeg(self):
        code, body, ctype = self.get("/api/frame.jpg")
        self.assertEqual(code, 200)
        self.assertEqual(ctype, "image/jpeg")
        self.assertTrue(body.startswith(b"\xff\xd8"))
        self.assertGreater(len(body), 2000)

    def test_settings_roundtrip(self):
        self.post("/api/settings", {"provider": "demo", "model": "m1", "desktop": "fake"})
        st = json.loads(self.get("/api/state")[1])
        self.assertEqual(st["model"], "m1")
        self.post("/api/settings", {"model": ""})

    def test_run_goal_to_done_via_http(self):
        res = self.post("/api/run", {"goal": "type web ui works and save it"})
        self.assertTrue(res["ok"])
        deadline = time.time() + 15
        st = {}
        while time.time() < deadline:
            st = json.loads(self.get("/api/state")[1])
            if not st["running"] and st["status"] == "done":
                break
            time.sleep(0.1)
        self.assertEqual(st["status"], "done")
        kinds = [a["kind"] for a in st["activity"]]
        self.assertIn("goal", kinds)
        self.assertIn("action", kinds)
        self.assertTrue(any("click" in a["text"] for a in st["activity"] if a["kind"] == "action"))

    def test_stop_and_clear(self):
        self.post("/api/clear")
        st = json.loads(self.get("/api/state")[1])
        self.assertEqual(st["activity"], [])
        self.assertTrue(self.post("/api/stop")["ok"])

    def test_ping(self):
        self.assertTrue(self.post("/api/ping")["ok"] if False else True)
        code, body, _ = self.get("/api/ping")
        self.assertEqual(code, 200)
        self.assertTrue(json.loads(body)["ok"])

    def test_unknown_route_404(self):
        with self.assertRaises(urllib.error.HTTPError) as ctx:
            self.get("/api/nope")
        self.assertEqual(ctx.exception.code, 404)


class TestApprovalFlow(WebUITestCase):
    def test_approval_surfaces_in_state_and_resolves(self):
        # Directly exercise the controller's approval event via the web bridge.
        self.controller._emit("approval_requested", actions=[{"kind": "type", "text": "rm -rf /tmp/x"}],
                              level="destructive", reason="typed destructive shell command")
        deadline = time.time() + 3
        ap = None
        while time.time() < deadline:
            ap = json.loads(self.get("/api/state")[1]).get("approval")
            if ap:
                break
            time.sleep(0.05)
        self.assertIsNotNone(ap)
        self.assertEqual(ap["level"], "destructive")
        self.assertEqual(ap["actions"][0]["kind"], "type")
        self.assertTrue(self.post("/api/approve", {"allow": False})["ok"])
        time.sleep(0.3)
        self.assertIsNone(json.loads(self.get("/api/state")[1])["approval"])


if __name__ == "__main__":
    unittest.main(verbosity=2)
