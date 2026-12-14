"""Hermes plugin: registers OpenDive tools natively (no MCP subprocess).

Install: copy this whole `integrations/hermes/` directory into
`$HERMES_HOME/plugins/opendive/` (or a profile's `plugins/` dir;
`hermes plugins` lists bundled + user plugins), then enable it:

    hermes plugins enable opendive        # if your Hermes has the toggle

Tools registered: opendive_screenshot, opendive_act, opendive_run,
opendive_doctor — thin wrappers over the same core the MCP server uses,
so behaviour (safety gate, providers, desktops) is identical either way.

Config (Hermes config.yaml, optional):

    plugins:
      entries:
        opendive:
          desktop: pyautogui      # fake | pyautogui
          provider: ollama        # demo | openai | anthropic | openrouter | …
          model: qwen2.5vl:3b

Env vars OPENDIVE_PROVIDER / OPENDIVE_MODEL / OPENDIVE_DESKTOP override.
"""
from __future__ import annotations

import json
import os

# --- tool schemas (OpenAI-function style, as Hermes expects) -----------------

SCREENSHOT_SCHEMA = {
    "name": "opendive_screenshot",
    "description": "Capture the current desktop screen as an image.",
    "parameters": {"type": "object", "properties": {}},
}

ACT_SCHEMA = {
    "name": "opendive_act",
    "description": "Execute one desktop action. Coordinates are normalized 0..1000 (x right, y down).",
    "parameters": {
        "type": "object",
        "properties": {
            "kind": {"type": "string", "enum": ["click", "double_click", "drag", "type", "key", "scroll", "move", "wait"]},
            "x": {"type": "number"}, "y": {"type": "number"},
            "x2": {"type": "number"}, "y2": {"type": "number"},
            "text": {"type": "string"}, "key": {"type": "string"},
            "ms": {"type": "integer"}, "amount": {"type": "integer"},
        },
        "required": ["kind"],
    },
}

RUN_SCHEMA = {
    "name": "opendive_run",
    "description": "Run a computer-use goal end-to-end with a vision-model provider (safety-gated, interruptible).",
    "parameters": {
        "type": "object",
        "properties": {
            "goal": {"type": "string"},
            "provider": {"type": "string"},
            "model": {"type": "string"},
            "desktop": {"type": "string"},
            "max_steps": {"type": "integer"},
        },
        "required": ["goal"],
    },
}

DOCTOR_SCHEMA = {
    "name": "opendive_doctor",
    "description": "Report OpenDive capabilities (desktop, screen size, providers).",
    "parameters": {"type": "object", "properties": {}},
}


def _harness():
    from opendive.harness import OpenDiveHarness

    return OpenDiveHarness(
        desktop=os.environ.get("OPENDIVE_DESKTOP", "fake"),
        provider=os.environ.get("OPENDIVE_PROVIDER", "demo"),
        model=os.environ.get("OPENDIVE_MODEL", ""),
    )


def _handle_screenshot(args, **kw):
    h = _harness()
    shot = h.screenshot()
    return json.dumps({"width": shot["width"], "height": shot["height"],
                       "mime": shot["mime"], "base64": shot["base64"]})


def _handle_act(args, **kw):
    return json.dumps(_harness().act(args.get("kind", ""), **{k: v for k, v in args.items() if k != "kind"}))


def _handle_run(args, **kw):
    return json.dumps(_harness().run_goal(args.get("goal", ""),
                                           provider=args.get("provider") or None,
                                           model=args.get("model") or None,
                                           desktop=args.get("desktop") or None,
                                           max_steps=args.get("max_steps") or None))


def _handle_doctor(args, **kw):
    return json.dumps(_harness().doctor())


def register(ctx) -> None:
    ctx.register_tool(name="opendive_screenshot", toolset="opendive",
                      schema=SCREENSHOT_SCHEMA, handler=_handle_screenshot,
                      description="Capture the current desktop screen.")
    ctx.register_tool(name="opendive_act", toolset="opendive",
                      schema=ACT_SCHEMA, handler=_handle_act,
                      description="Execute one safety-gated desktop action (normalized coords).")
    ctx.register_tool(name="opendive_run", toolset="opendive",
                      schema=RUN_SCHEMA, handler=_handle_run,
                      description="Run a computer-use goal end-to-end with a vision provider.")
    ctx.register_tool(name="opendive_doctor", toolset="opendive",
                      schema=DOCTOR_SCHEMA, handler=_handle_doctor,
                      description="Report OpenDive capabilities.")
