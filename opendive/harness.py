"""Generic agentic-harness adapter.

Any harness that can call Python functions (Hermes plugins, OpenClaw
JS/TS via a subprocess bridge, LangChain tools, a plain script) can drive
OpenDive through thisoberface — no MCP required on either side:

    from opendive.harness import OpenDiveHarness

    h = OpenDiveHarness(desktop="pyautogui", provider="ollama", model="qwen2.5vl:3b")
    shot = h.screenshot()            # {mime, base64, width, height}
    h.act("click", x=500, y=300)     # one action, safety-gated
    result = h.run_goal("open mail and draft a reply to Sam")

For MCP-native harnesses (Hermes, OpenClaw, Claude Code, Cursor, …) use
`opendive serve-mcp` instead — see integrations/ for ready-made configs.
"""
from __future__ import annotations

from . import __version__
from .actions import Action
from .agent import Agent
from .config import Config
from .desktop import frame_to_base64, load_desktop
from .providers import list_providers_names, load_provider
from .safety import SafetyGate


class OpenDiveHarness:
    """One object a harness can hold: screenshot / act / run_goal / doctor."""

    def __init__(self, desktop: str = "fake", provider: str = "demo", model: str = "",
                 base_url: str = "", api_key: str = "", max_steps: int = 60,
                 frame_max_side: int = 1280, frame_format: str = "JPEG"):
        self.desktop_name = desktop
        self.provider_name = provider
        self.model = model
        self.base_url = base_url
        self.api_key = api_key
        self.max_steps = max_steps
        self.frame_max_side = frame_max_side
        self.frame_format = frame_format
        self._desktop = None

    def _desktop_obj(self):
        if self._desktop is None:
            self._desktop = load_desktop(self.desktop_name)
        return self._desktop

    def screenshot(self) -> dict:
        d = self._desktop_obj()
        img = d.screenshot()
        return {"mime": "image/png", "base64": frame_to_base64(img),
                "width": img.size[0], "height": img.size[1]}

    def act(self, kind: str, **kwargs) -> dict:
        """Execute one safety-gated action. Coordinates are 0..1000."""
        allowed_keys = ("x", "y", "x2", "y2", "text", "key", "ms", "amount")
        action = Action(kind=kind, **{k: kwargs[k] for k in allowed_keys if k in kwargs})
        gate = SafetyGate()
        allowed, held = gate.check_batch([action])
        if held or not allowed:
            return {"ok": False, "executed": False,
                    "reason": f"held/blocked by safety gate ({kind})"}
        for a in allowed:
            self._desktop_obj().execute(a)
        return {"ok": True, "executed": True, "action": action.to_dict()}

    def run_goal(self, goal: str, provider: str | None = None, model: str | None = None,
                 desktop: str | None = None, max_steps: int | None = None) -> dict:
        cfg = Config.load(provider=provider or self.provider_name,
                          model=model or self.model,
                          desktop=desktop or self.desktop_name,
                          base_url=self.base_url or "",
                          max_steps=max_steps or self.max_steps,
                          frame_max_side=self.frame_max_side,
                          frame_format=self.frame_format)
        prov = load_provider(cfg.provider, model=cfg.model, base_url=cfg.base_url,
                             api_key=self.api_key)
        desk = load_desktop(cfg.desktop)
        agent = Agent(desk, prov, cfg, safety=SafetyGate())
        result = agent.run(goal)
        return {
            "status": result.status, "message": result.message,
            "steps": result.steps, "actions": result.actions_executed,
            "elapsed": round(result.elapsed, 3), "goal": goal,
            "provider": cfg.provider, "model": cfg.model, "desktop": cfg.desktop,
        }

    def doctor(self) -> dict:
        d = self._desktop_obj()
        return {
            "opendive": __version__,
            "desktop": self.desktop_name,
            "screen": list(d.size()),
            "providers": list_providers_names(),
            "default_provider": self.provider_name,
            "default_model": self.model,
        }

    # LangChain/LangGraph-friendly tool specs (name -> (description, fn))
    def langchain_tools(self):
        try:
            from langchain_core.tools import tool
        except Exception as e:
            raise RuntimeError("langchain-core not installed — pip install 'opendive[harness]'") from e

        harness = self

        @tool
        def opendive_screenshot() -> str:
            """Capture the current screen."""
            return str(harness.screenshot())

        @tool
        def opendive_run(goal: str) -> str:
            """Run a computer-use goal end-to-end."""
            return str(harness.run_goal(goal))

        return [opendive_screenshot, opendive_run]
