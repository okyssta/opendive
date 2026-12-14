"""OpenDive command line.

Examples:
    opendive run "type hello world and save it"            # demo brain + fake desktop
    opendive run --provider openai --model gpt-4o "open Settings and turn on dark mode"
    opendive run --provider ollama --model qwen2.5-vl:7b --desktop pyautogui "…"
    opendive doctor                                        # check providers + desktop
    opendive serve-mcp                                     # MCP server on stdio
"""
from __future__ import annotations

import argparse
import json
import os
import sys

from . import __version__
from .agent import Agent
from .config import Config
from .desktop import load_desktop
from .providers import list_providers, load_provider
from .safety import SafetyGate, make_cli_confirm


def _print_event(event, **kw):
    if event == "say":
        print(f"  💬 {kw.get('text', '')}")
    elif event == "action":
        a = kw.get("action", {})
        extra = a.get("text") or (f"({a.get('x')},{a.get('y')})" if a.get("x") is not None else "")
        print(f"  ▸ {a.get('kind')} {extra}".rstrip())
    elif event == "blocked":
        print("  ⛔ blocked by safety gate:", kw.get("actions"))


def _cmd_run(args) -> int:
    cfg = Config.load(provider=args.provider, model=args.model,
                      desktop=args.desktop, base_url=args.base_url or "",
                      max_steps=args.max_steps, fps=args.fps,
                      mouse_speed=args.mouse_speed,
                      require_confirm_always=args.confirm_all)
    provider = load_provider(cfg.provider, model=cfg.model, base_url=cfg.base_url, api_key=getattr(args, "api_key", ""))
    desktop = load_desktop(cfg.desktop)
    safety = SafetyGate(confirm_fn=None if args.trust else make_cli_confirm(),
                        require_confirm_always=args.confirm_all,
                        pause_seconds=args.pause)
    agent = Agent(desktop, provider, cfg, safety=safety, on_event=_print_event)
    goal = " ".join(args.goal)
    print(f"OpenDive v{__version__} — provider={provider.name} desktop={desktop.name}")
    print(f"Goal: {goal}\n")
    result = agent.run(goal)
    print(f"\n[{result.status}] {result.message} "
          f"({result.steps} steps, {result.actions_executed} actions, {result.elapsed:.2f}s)")
    return 0 if result.status == "done" else 1


def _cmd_providers(args) -> int:
    print(f"OpenDive knows {len(list_providers())} providers.\n")
    for p in list_providers():
        mark = "✓ key set" if p["key_set"] else "· no key"
        model = p["default_model"] or "(pass --model)"
        print(f"  {p['name']:<22} {mark:<10} {model}")
        if p["note"]:
            print(f"  {'':<22} {p['note']}")
    print("\nLocal: ollama, lmstudio, llama-cpp, vllm — no key needed.")
    print("OAuth/cloud-SDK routes (bedrock, vertex, copilot, qwen-oauth): see notes above.")
    return 0


def _cmd_doctor(args) -> int:
    print(f"OpenDive v{__version__}\n")
    checks = []
    try:
        from PIL import Image  # noqa: F401
        checks.append(("Pillow", "ok"))
    except Exception as e:
        checks.append(("Pillow", f"MISSING ({e}) — pip install opendive"))
    try:
        import pyautogui  # noqa: F401
        checks.append(("pyautogui (real desktop)", "installed"))
    except Exception:
        checks.append(("pyautogui (real desktop)", "not installed — using fake desktop (pip install 'opendive[real-desktop]')"))
    checks.append(("DISPLAY", os.environ.get("DISPLAY") or "(none — headless)"))
    # providers: every known name + key status (never prints secrets)
    for p in list_providers():
        if p["name"] in ("demo", "ollama", "lmstudio", "llama-cpp", "vllm", "openai-codex-proxy"):
            checks.append((f"provider {p['name']}", "available (local/no key)"))
        else:
            checks.append((f"provider {p['name']}", "key set" if p["key_set"] else f"no key ({', '.join(p['env_vars'])})"))
    try:
        d = load_desktop("fake")
        d.execute(type("A", (), {"kind": "click", "x": 320, "y": 330, "y2": None, "x2": None,
                                 "text": None, "key": None, "ms": None, "amount": None})())
        checks.append(("fake desktop", f"renders {d.size()}"))
    except Exception as e:
        checks.append(("fake desktop", f"ERROR {e}"))
    for name, status in checks:
        print(f"  {name:<28} {status}")
    return 0


def _cmd_mcp(args) -> int:
    from .mcp_server import serve_stdio
    serve_stdio()
    return 0


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="opendive", description="OpenDive — open-source computer-use agent")
    p.add_argument("--version", action="version", version=f"OpenDive {__version__}")
    sub = p.add_subparsers(dest="cmd")

    r = sub.add_parser("run", help="run a goal on a desktop")
    r.add_argument("goal", nargs="+", help="what to do, in plain words")
    r.add_argument("--provider", default="", help="demo|openai|anthropic|ollama|huggingface")
    r.add_argument("--model", default="", help="model id for the provider")
    r.add_argument("--base-url", default="", help="OpenAI-compatible base URL override")
    r.add_argument("--api-key", default="", help="provider API key (prefer env vars; never commit this)")
    r.add_argument("--desktop", default="", help="fake (default) | pyautogui")
    r.add_argument("--max-steps", type=int, default=60)
    r.add_argument("--fps", type=float, default=4.0, help="screen stream rate")
    r.add_argument("--mouse-speed", type=float, default=1.0, help="1.0 normal, >1 faster, <1 slower")
    r.add_argument("--pause", type=float, default=0.0, help="seconds to pause before destructive actions")
    r.add_argument("--confirm-all", action="store_true", help="confirm every action batch")
    r.add_argument("--trust", action="store_true", help="do not prompt for sensitive actions (destructive still blocked)")
    r.set_defaults(fn=_cmd_run)

    pv = sub.add_parser("providers", help="list all supported providers and key status")
    pv.set_defaults(fn=_cmd_providers)

    d = sub.add_parser("doctor", help="check providers and desktop backends")
    d.set_defaults(fn=_cmd_doctor)

    m = sub.add_parser("serve-mcp", help="run the MCP server (stdio) so any MCP agent can drive OpenDive")
    m.set_defaults(fn=_cmd_mcp)
    return p


def main(argv=None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    if not getattr(args, "fn", None):
        parser.print_help()
        return 2
    return args.fn(args)


if __name__ == "__main__":
    sys.exit(main())
