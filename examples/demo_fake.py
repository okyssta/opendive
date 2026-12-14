"""OpenDive end-to-end demo on the fake desktop (no display, no network).

    python examples/demo_fake.py
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from opendive.agent import Agent
from opendive.config import Config
from opendive.desktop import FakeDesktop
from opendive.overlay import annotate
from opendive.providers import DemoProvider


def main() -> int:
    desktop = FakeDesktop()
    agent = Agent(desktop, DemoProvider(), Config(max_steps=10),
                  on_event=lambda e, **kw: print(f"[{e}]", kw))
    result = agent.run("type hello from opendive and save it")
    print("status:", result.status, result.message)
    print("typed:", desktop.text, "| saved:", desktop.saved_text)
    out = Path(__file__).resolve().parent.parent / "demo_final.png"
    annotate(desktop.screenshot(), say="Done — text typed and saved.").save(out)
    print("final frame saved to", out)
    return 0 if result.status == "done" else 1


if __name__ == "__main__":
    raise SystemExit(main())
