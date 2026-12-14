"""MCP server for OpenDive — any MCP-compatible agent (Claude Code,
Cursor, Hermes, ...) can drive a desktop through OpenDive.

Protocol: JSON-RPC 2.0 over stdio (the standard MCP transport).
Tools:
  opendive_screenshot   -> PNG base64 + dimensions
  opendive_act          -> execute one action (normalized coords)
  opendive_run          -> run a full goal with a model provider
  opendive_doctor       -> capabilities report

No third-party MCP SDK required — stdlib only.
"""
from __future__ import annotations

import json
import sys

from . import __version__
from .actions import Action
from .agent import Agent
from .config import Config
from .desktop import frame_to_base64, load_desktop
from .providers import list_providers_names, load_provider
from .safety import SafetyGate


class OpenDiveMCP:
    def __init__(self, desktop_name: str = "fake", provider_name: str = "demo", model: str = ""):
        self._desktop_name = desktop_name
        self._provider_name = provider_name
        self._model = model
        self._desktop = None

    def _desktop_obj(self):
        if self._desktop is None:
            self._desktop = load_desktop(self._desktop_name)
        return self._desktop

    # -- tools ----------------------------------------------------------
    def tool_screenshot(self, args: dict) -> dict:
        d = self._desktop_obj()
        img = d.screenshot()
        return {"content": [
            {"type": "text", "text": f"{d.size()[0]}x{d.size()[1]}"},
            {"type": "image", "data": frame_to_base64(img), "mimeType": "image/png"},
        ]}

    def tool_act(self, args: dict) -> dict:
        d = self._desktop_obj()
        action = Action(**{k: args[k] for k in
                           ("kind", "x", "y", "x2", "y2", "text", "key", "ms", "amount")
                           if k in args})
        safety = SafetyGate()
        allowed, held = safety.check_batch([action])
        if held:
            return {"content": [{"type": "text",
                                 "text": f"held by safety gate ({action.kind}); not executed"}], "isError": True}
        for a in allowed:
            d.execute(a)
        return {"content": [{"type": "text", "text": f"executed {action.kind}"}]}

    def tool_run(self, args: dict) -> dict:
        goal = args.get("goal") or ""
        if not goal:
            return {"content": [{"type": "text", "text": "goal is required"}], "isError": True}
        cfg = Config.load(provider=args.get("provider") or self._provider_name,
                          model=args.get("model") or self._model,
                          desktop=args.get("desktop") or self._desktop_name,
                          max_steps=int(args.get("max_steps", 60)))
        provider = load_provider(cfg.provider, model=cfg.model, base_url=cfg.base_url,
                                 api_key=args.get("api_key", ""))
        desktop = load_desktop(cfg.desktop)
        agent = Agent(desktop, provider, cfg, safety=SafetyGate())
        result = agent.run(goal)
        payload = {
            "status": result.status, "message": result.message,
            "steps": result.steps, "actions": result.actions_executed,
            "elapsed": round(result.elapsed, 3),
        }
        return {"content": [{"type": "text", "text": json.dumps(payload)}]}

    def tool_doctor(self, args: dict) -> dict:
        d = self._desktop_obj()
        info = {
            "opendive": __version__,
            "desktop": self._desktop_name,
            "screen": list(d.size()),
            "providers": list_providers_names(),
        }
        return {"content": [{"type": "text", "text": json.dumps(info)}]}

    # -- JSON-RPC -------------------------------------------------------
    def handle(self, msg: dict) -> dict | None:
        method = msg.get("method", "")
        mid = msg.get("id")
        params = msg.get("params") or {}
        if method == "initialize":
            return self._resp(mid, {
                "protocolVersion": "2024-11-05",
                "capabilities": {"tools": {}},
                "serverInfo": {"name": "opendive", "version": __version__},
            })
        if method == "notifications/initialized":
            return None
        if method == "tools/list":
            return self._resp(mid, {"tools": self._tool_defs()})
        if method == "tools/call":
            name = params.get("name", "")
            arguments = params.get("arguments") or {}
            dispatch = {
                "opendive_screenshot": self.tool_screenshot,
                "opendive_act": self.tool_act,
                "opendive_run": self.tool_run,
                "opendive_doctor": self.tool_doctor,
            }
            fn = dispatch.get(name)
            if fn is None:
                return self._resp(mid, {"content": [{"type": "text", "text": f"unknown tool {name}"}], "isError": True})
            return self._resp(mid, fn(arguments))
        if method == "ping":
            return self._resp(mid, {})
        return self._resp(mid, {"error": {"code": -32601, "message": f"method not found: {method}"}})

    @staticmethod
    def _resp(mid, result):
        return {"jsonrpc": "2.0", "id": mid, "result": result}

    @staticmethod
    def _tool_defs():
        action_props = {
            "kind": {"type": "string", "enum": ["click", "double_click", "drag", "type", "key", "scroll", "move", "wait"]},
            "x": {"type": "number"}, "y": {"type": "number"},
            "x2": {"type": "number"}, "y2": {"type": "number"},
            "text": {"type": "string"}, "key": {"type": "string"},
            "ms": {"type": "integer"}, "amount": {"type": "integer"},
        }
        return [
            {"name": "opendive_screenshot", "description": "Capture the current screen (PNG).",
             "inputSchema": {"type": "object", "properties": {}}},
            {"name": "opendive_act", "description": "Execute one desktop action. Coordinates are normalized 0..1000.",
             "inputSchema": {"type": "object", "properties": action_props, "required": ["kind"]}},
            {"name": "opendive_run", "description": "Run a goal end-to-end with a vision model provider.",
             "inputSchema": {"type": "object", "properties": {
                 "goal": {"type": "string"},
                 "provider": {"type": "string", "description": "demo|openai|anthropic|ollama|openrouter|opencode-zen|opencode-go|nous|deepseek|xai|… (40+ — see opendive providers)"},
                 "model": {"type": "string"},
                 "desktop": {"type": "string"},
                 "max_steps": {"type": "integer"}}}},
            {"name": "opendive_doctor", "description": "Report OpenDive capabilities.",
             "inputSchema": {"type": "object", "properties": {}}},
        ]


def serve_stdio(desktop_name: str = "fake", provider_name: str = "demo", model: str = ""):
    server = OpenDiveMCP(desktop_name, provider_name, model)
    for line in sys.stdin:
        line = line.strip()
        if not line:
            continue
        try:
            msg = json.loads(line)
        except json.JSONDecodeError:
            continue
        resp = server.handle(msg)
        if resp is not None:
            sys.stdout.write(json.dumps(resp) + "\n")
            sys.stdout.flush()
