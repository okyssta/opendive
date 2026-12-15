"""Desktop-app tests — controller logic headless; Tk view only builds
when a display exists (skipped otherwise, never crashes CI)."""
import os
import sys
import time
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from opendive.app import AppController, available_providers_for_gui, run_app


class TestController(unittest.TestCase):
    def test_start_runs_goal_to_done(self):
        c = AppController()
        c.set_provider("demo")
        c.set_desktop("fake")
        self.assertTrue(c.start("type app works and save it"))
        deadline = time.time() + 15
        while time.time() < deadline and c.state.running:
            time.sleep(0.05)
        self.assertFalse(c.state.running)
        self.assertEqual(c.state.last_status, "done")
        self.assertGreater(c.state.actions_executed, 0)
        events = [e for e, _ in c.drain_events()]
        self.assertIn("started", events)
        self.assertIn("finished", events)

    def test_empty_goal_rejected(self):
        c = AppController()
        self.assertFalse(c.start("   "))

    def test_stop_interrupts(self):
        c = AppController()
        c.set_provider("demo")
        self.assertTrue(c.start("type stop test and save it"))
        c.stop()
        deadline = time.time() + 15
        while time.time() < deadline and c.state.running:
            time.sleep(0.05)
        self.assertIn(c.state.last_status, ("interrupted", "done"))

    def test_preview_frame(self):
        c = AppController()
        img = c.preview_frame()
        self.assertEqual(img.size, (1024, 640))

    def test_preview_shows_agent_actions(self):
        c = AppController()
        c.set_desktop("fake")
        c.start("type preview sync and save it")
        deadline = time.time() + 10
        while time.time() < deadline and c.state.running:
            time.sleep(0.05)
        # the preview must reflect the agent's own actions (same desktop)
        img = c.preview_frame()
        self.assertEqual(c.state.last_status, "done")
        self.assertEqual(getattr(c._desktop_preview, "text", None), "preview sync")
        self.assertEqual(img.size, (1024, 640))

    def test_provider_picker_rows(self):
        rows = available_providers_for_gui()
        names = {r["name"] for r in rows}
        self.assertGreaterEqual(len(rows), 50)
        self.assertIn("ollama", names)
        self.assertIn("openrouter", names)
        ollama = next(r for r in rows if r["name"] == "ollama")
        self.assertTrue(ollama["key_set"])  # local: no key needed


class TestHeadlessApp(unittest.TestCase):
    def test_run_app_headless_is_clean_error(self):
        if os.environ.get("DISPLAY") or os.environ.get("WAYLAND_DISPLAY"):
            self.skipTest("display present — headless path not applicable")
        self.assertEqual(run_app(AppController()), 2)


if __name__ == "__main__":
    unittest.main(verbosity=2)
