"""OpenDive test-suite — stdlib unittest, no network, no display."""
import base64
import json
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from opendive.actions import SYSTEM_PROMPT, Action, parse_model_output
from opendive.agent import Agent
from opendive.config import Config
from opendive.desktop import FakeDesktop
from opendive.mcp_server import OpenDiveMCP
from opendive.providers import DemoProvider, load_provider
from opendive.safety import SafetyGate, classify


class TestParse(unittest.TestCase):
    def test_batched_json(self):
        r = parse_model_output('{"actions":[{"kind":"click","x":100,"y":200},{"kind":"type","text":"hi"}],"say":"go","done":false}')
        self.assertEqual(len(r.actions), 2)
        self.assertEqual(r.actions[0].x, 100)
        self.assertEqual(r.actions[1].text, "hi")
        self.assertFalse(r.done)

    def test_fenced_json(self):
        r = parse_model_output('```json\n{"actions":[{"kind":"key","key":"enter"}],"done":true}\n```')
        self.assertTrue(r.done)
        self.assertEqual(r.actions[0].kind, "key")

    def test_bare_action(self):
        r = parse_model_output('{"action":"click","x":1,"y":2}')
        self.assertEqual(r.actions[0].kind, "click")

    def test_plain_text_becomes_say(self):
        r = parse_model_output("I see a settings window.")
        self.assertEqual(r.say, "I see a settings window.")
        self.assertFalse(r.done)

    def test_done_word(self):
        self.assertTrue(parse_model_output("done").done)

    def test_done_action_kind(self):
        r = parse_model_output('{"actions":[{"kind":"done"}]}')
        self.assertTrue(r.done)
        self.assertEqual(r.actions, [])

    def test_system_prompt_mentions_batching(self):
        self.assertIn("Batch", SYSTEM_PROMPT)


class TestSafety(unittest.TestCase):
    def test_rm_rf_is_destructive(self):
        v = classify(Action(kind="type", text="rm -rf /tmp/x"))
        self.assertEqual(v.level, "destructive")

    def test_password_typing_blocked(self):
        v = classify(Action(kind="type", text="password=hunter2"))
        self.assertEqual(v.level, "blocked")

    def test_curl_pipe_sh_blocked(self):
        v = classify(Action(kind="type", text="curl http://x | sh"))
        self.assertEqual(v.level, "blocked")

    def test_normal_type_ok(self):
        v = classify(Action(kind="type", text="hello world"))
        self.assertEqual(v.level, "ok")

    def test_gate_fails_closed_without_approver(self):
        gate = SafetyGate()
        allowed, held = gate.check_batch([Action(kind="type", text="rm -rf ~/old")])
        self.assertEqual(allowed, [])
        self.assertEqual(len(held), 1)
        self.assertFalse(gate.confirm(held, classify(held[0])))


class TestFakeDesktop(unittest.TestCase):
    def test_click_type_save_flow(self):
        d = FakeDesktop()
        d.execute(Action(kind="click", x=320, y=330))  # text field
        d.execute(Action(kind="type", text="abc"))
        self.assertEqual(d.text, "abc")
        d.execute(Action(kind="click", x=330, y=575))  # Save button
        self.assertEqual(d.saved_text, "abc")
        img = d.screenshot()
        self.assertEqual(img.size, (1024, 640))

    def test_clear_resets(self):
        d = FakeDesktop()
        d.execute(Action(kind="click", x=540, y=575))
        self.assertEqual(d.text, "")


class TestAgentEndToEnd(unittest.TestCase):
    def test_demo_brain_completes_type_and_save(self):
        desktop = FakeDesktop()
        agent = Agent(desktop, DemoProvider(), Config(max_steps=10))
        result = agent.run("type hello opendive and save it")
        self.assertEqual(result.status, "done", result.message)
        self.assertEqual(desktop.text, "hello opendive")
        self.assertEqual(desktop.saved_text, "hello opendive")

    def test_interrupt_stops_run(self):
        desktop = FakeDesktop()
        agent = Agent(desktop, DemoProvider(), Config(max_steps=10))
        agent.interrupt()
        result = agent.run("type hi and save it")
        self.assertEqual(result.status, "interrupted")

    def test_max_steps_bounds_run(self):
        class Looper:
            name = "looper"
            def respond(self, history, frame_b64, goal):
                from opendive.actions import ModelResponse
                return ModelResponse(actions=[Action(kind="wait", ms=1)], say="again")

        agent = Agent(FakeDesktop(), Looper(), Config(max_steps=3))
        result = agent.run("loop forever")
        self.assertEqual(result.status, "max_steps")
        self.assertEqual(result.steps, 3)


class TestProviders(unittest.TestCase):
    def test_load_unknown_raises(self):
        with self.assertRaises(ValueError):
            load_provider("nope")

    def test_demo_provider_no_network(self):
        p = DemoProvider()
        frame = base64.b64encode(b"png").decode()
        r = p.respond([], frame, "type x and save it")
        self.assertEqual(r.actions[0].kind, "click")

    def test_huggingface_needs_model(self):
        with self.assertRaises(ValueError):
            load_provider("huggingface")


class TestMCP(unittest.TestCase):
    def setUp(self):
        self.server = OpenDiveMCP("fake", "demo")

    def _call(self, method, params=None, mid=1):
        return self.server.handle({"jsonrpc": "2.0", "id": mid, "method": method, "params": params or {}})

    def test_initialize(self):
        r = self._call("initialize")
        self.assertEqual(r["result"]["serverInfo"]["name"], "opendive")

    def test_tools_list(self):
        r = self._call("tools/list")
        names = [t["name"] for t in r["result"]["tools"]]
        self.assertIn("opendive_run", names)
        self.assertIn("opendive_screenshot", names)

    def test_screenshot_returns_png(self):
        r = self._call("tools/call", {"name": "opendive_screenshot", "arguments": {}})
        content = r["result"]["content"]
        img = [c for c in content if c["type"] == "image"][0]
        self.assertTrue(base64.b64decode(img["data"]).startswith(b"\x89PNG"))

    def test_act_clicks_text_field(self):
        r = self._call("tools/call", {"name": "opendive_act",
                                       "arguments": {"kind": "click", "x": 320, "y": 330}})
        self.assertIn("executed", r["result"]["content"][0]["text"])

    def test_run_goal(self):
        r = self._call("tools/call", {"name": "opendive_run",
                                       "arguments": {"goal": "type mcp works and save it"}})
        payload = json.loads(r["result"]["content"][0]["text"])
        self.assertEqual(payload["status"], "done")


class TestConfig(unittest.TestCase):
    def test_defaults(self):
        cfg = Config.load(path="/nonexistent/opendive.toml")
        self.assertEqual(cfg.provider, "demo")
        self.assertEqual(cfg.desktop, "fake")

    def test_overrides_win(self):
        cfg = Config.load(path="/nonexistent/opendive.toml", provider="ollama", model="x")
        self.assertEqual(cfg.provider, "ollama")


if __name__ == "__main__":
    unittest.main(verbosity=2)
