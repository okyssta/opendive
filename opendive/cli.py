"""OpenDive command line.

Examples:
    opendive app                                            # small windowed app (Tk)
    opendive run "type hello world and save it"            # demo brain + fake desktop
    opendive run --provider openai --model gpt-4o "open Settings and turn on dark mode"
    opendive run --provider ollama --model qwen2.5vl:3b --desktop pyautogui "…"
    opendive local status                                  # discover local runtimes/models
    opendive local install fast                            # pull a small VLM (one click)
    opendive local serve ~/models/qwen2.5-vl.gguf         # llama.cpp/vLLM on :8080
    opendive doctor                                        # check providers + desktop
    opendive serve-mcp                                     # MCP server on stdio
"""
from __future__ import annotations

import argparse
import json
import os
import sys
import time

from . import __version__
from .agent import Agent
from .config import Config
from .desktop import load_desktop
from .local_models import RECOMMENDED_MODELS, LocalRuntimeManager
from .providers import list_providers, load_provider
from .safety import SafetyGate, make_cli_confirm
from .voice import Transcriber, VoiceSession, voice_status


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
                      require_confirm_always=args.confirm_all,
                      frame_max_side=args.frame_max_side,
                      frame_format=args.frame_format)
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


def _cmd_local(args) -> int:
    mgr = LocalRuntimeManager()
    sub = getattr(args, "local_cmd", "")
    if sub == "status":
        st = mgr.status()
        print(f"OpenDive local runtimes\n")
        print(f"  ollama binary : {st.ollama_binary or '(not found — install from https://ollama.com/download)'}")
        print(f"  ollama server : {'running' if st.ollama_running else 'not reachable at ' + mgr.ollama_url}")
        if st.ollama_models:
            print(f"  ollama models : {', '.join(st.ollama_models)}")
        print(f"  LM Studio     : {'running — ' + ', '.join(st.lmstudio_models) if st.lmstudio_running else 'not reachable at ' + mgr.lmstudio_url}")
        print(f"  llama.cpp     : {st.llama_cpp_binary or '(not found)'}")
        print(f"  vLLM          : {st.vllm_binary or '(not found)'}")
        rec = mgr.recommend()
        print(f"\n  Recommended next: {rec.get('tag', '?')} — {rec.get('tier', '')}")
        if rec.get("install_command"):
            print(f"  Install it    : {rec['install_command']}")
        print(f"  Then run      : {rec.get('run_command', '')}")
        for e in st.errors:
            print(f"  · {e}")
        return 0
    if sub == "install":
        target = getattr(args, "target", "fast") or "fast"
        info = RECOMMENDED_MODELS.get(target)
        if info:
            print(f"Installing {info['tag']} ({info['size_gb']} GB, {info['tier']})…\n")
        result = mgr.install(target)
        if result.get("ok"):
            print(f"\n✓ {result['tag']} installed. Run it with:\n  {result['run_command']}")
            return 0
        print(f"\n✗ {result.get('error')}")
        return 1
    if sub == "serve":
        result = mgr.serve_local(args.model_path, port=args.port,
                                 ctx_size=args.ctx_size, gpu_layers=args.gpu_layers)
        if result.get("ok"):
            print(f"✓ {result['kind']} serving on {result['base_url']} (pid {result['pid']})")
            print(f"  Run: {result['run_command']}")
            print(f"  {result['note']}")
            return 0
        print(f"✗ {result.get('error')}")
        return 1
    if sub == "recommend":
        rec = mgr.recommend(getattr(args, "model", "") or "")
        print(json.dumps(rec, indent=2))
        return 0
    print("Usage: opendive local {status|install [fast|balanced|gemma|llava|tiny|<tag>]|serve <gguf>|recommend [model]}")
    return 2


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
    # voice input (local-first; actionable when absent)
    try:
        from .voice import voice_status as _vs
        vs = _vs()
        checks.append(("voice capture", "yes — " + str(vs.get(" recorder")) if vs["capture_available"] else "NO — install ffmpeg or pip install 'opendive[voice]'"))
        checks.append(("voice STT", f"{vs['preferred_engine']} (engines: {', '.join(vs['engines'])})"))
    except Exception as e:
        checks.append(("voice", f"check failed: {e}"))
    # local runtimes (one section, honest status)
    try:
        mgr = LocalRuntimeManager()
        st = mgr.status()
        checks.append(("local ollama", "running — models: " + (", ".join(st.ollama_models) or "(none — opendive local install fast)")
                       if st.ollama_running else
                       (f"binary {st.ollama_binary}, server not reachable — run `ollama serve` or `opendive local install fast`"
                        if st.ollama_binary else "not installed — https://ollama.com/download")))
        checks.append(("local LM Studio", "running" if st.lmstudio_running else "not reachable (optional)"))
        checks.append(("local llama.cpp/vLLM", f"llama.cpp: {st.llama_cpp_binary or '—'} · vLLM: {st.vllm_binary or '—'}"))
    except Exception as e:
        checks.append(("local runtimes", f"check failed: {e}"))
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
    try:
        from .icon import icon_path
        ico = icon_path(64)
        checks.append(("app icon", f"ok — {ico.name}" if ico else "missing (python -m opendive.icon)"))
    except Exception as e:
        checks.append(("app icon", f"ERROR {e}"))
    try:
        from . import desktop_entry
        checks.append(("desktop entry", "installed" if desktop_entry.installed() else "not installed — `opendive install`"))
    except Exception:
        pass
    for name, status in checks:
        print(f"  {name:<28} {status}")
    return 0


def _cmd_voice(args) -> int:
    sub = getattr(args, "voice_cmd", "")
    cfg = Config.load()
    extra = cfg.extra if isinstance(cfg.extra, dict) else {}
    engine = getattr(args, "engine", "") or extra.get("voice_engine", "auto")
    model = getattr(args, "model", "") or extra.get("voice_model", "small")
    tr = Transcriber(engine=engine, model=model,
                     language=getattr(args, "lang", "") or os.environ.get("OPENDIVE_VOICE_LANG", "en"),
                     base_url=getattr(args, "base_url", "") or cfg.base_url)
    if sub == "status":
        st = voice_status()
        st["requested_engine"] = engine
        st["requested_model"] = model
        print("OpenDive voice input\n")
        print(f"  capture      : {'yes — ' + str(st.get(' recorder')) if st['capture_available'] else 'NO (install ffmpeg or: pip install \"opendive[voice]\")'}")
        print(f"  engines      : {', '.join(st['engines'])}")
        print(f"  preferred    : {st['preferred_engine']} (local-first; cloud only with openai-compatible)")
        print(f"  {st['note']}")
        return 0 if st["capture_available"] else 1
    if sub == "talk":
        session = VoiceSession(transcriber=tr)
        print("🎤 Listening… speak your goal (Ctrl+C to cancel)")
        try:
            text = session.push_to_talk()
        except KeyboardInterrupt:
            print("\n(cancelled)")
            return 130
        if text:
            print(f"🎤 You said: {text}")
            run = getattr(args, "run", False)
            if run:
                run_args = argparse.Namespace(
                    goal=[text], provider=getattr(args, "provider", "") or cfg.provider,
                    model=getattr(args, "run_model", "") or cfg.model,
                    base_url=cfg.base_url, desktop=getattr(args, "desktop", "") or cfg.desktop,
                    api_key="", max_steps=60, fps=cfg.fps, mouse_speed=cfg.mouse_speed,
                    confirm_all=False, trust=False, pause=0.0,
                    frame_max_side=cfg.frame_max_side, frame_format=cfg.frame_format)
                return _cmd_run(run_args)
            print("  (goal box only — add --run to execute it)")
            return 0
        print("(no speech heard — check mic / install a local engine: pip install 'opendive[voice]')")
        return 1
    if sub == "listen":
        heard = []

        def on_transcript(t):
            heard.append(t)
            print(f"🎤 {t}")
            print('  (say "hey dive …" for a goal, "stop" to interrupt, Ctrl+C to exit)')

        session = VoiceSession(transcriber=tr, on_transcript=on_transcript,
                               on_stop_requested=lambda: print("🛑 stop heard (nothing running in CLI listen mode)"),
                               on_error=lambda m: print(f"  voice error: {m}"))
        print('👂 Listening… say "hey dive open mail" — Ctrl+C to exit')
        session.start_continuous()
        try:
            while True:
                time.sleep(0.5)
        except KeyboardInterrupt:
            session.stop_continuous()
            print(f"\n(stopped; heard {len(heard)} utterance(s))")
            return 0
    print("Usage: opendive voice {status|talk [--run]|listen} [--engine E --model M --lang L]")
    return 2


def _cmd_dock(args) -> int:
    from .session import run_dock
    return run_dock(x=getattr(args, "x", None), y=getattr(args, "y", None),
                    provider=getattr(args, "provider", "") or "",
                    model=getattr(args, "model", "") or "",
                    desktop=getattr(args, "desktop", "") or "")


def _cmd_install(args) -> int:
    from . import install as inst
    if getattr(args, "status", False):
        print(json.dumps(inst.status(), indent=2))
        return 0
    if getattr(args, "uninstall", False):
        res = inst.uninstall()
        print("Removed:", ", ".join(res["removed"]) or "(nothing installed)")
        return 0
    res = inst.install()
    print(inst.summary_text(res))
    return 0


def _has_display() -> bool:
    if sys.platform in ("darwin", "win32"):
        return True
    return bool(os.environ.get("DISPLAY") or os.environ.get("WAYLAND_DISPLAY"))


def _cmd_app(args) -> int:
    if getattr(args, "tk", False):
        from .app import run_app
        return run_app()
    from .webui import find_app_window_browser, serve
    if not _has_display() and not find_app_window_browser():
        print("OpenDive app needs a display.")
        print("  no DISPLAY/WAYLAND_DISPLAY (headless host)")
        print("  On a server: opendive web   (serves the UI, open the URL from your laptop)")
        print("  Or: xvfb-run -a opendive app --tk   /   opendive run …")
        return 2
    return serve(port=0, open_window=True, force_browser_tab=getattr(args, "browser", False))


def _cmd_web(args) -> int:
    from .webui import serve
    return serve(port=int(getattr(args, "port", 0) or 0), open_window=False, watchdog=False)


def _cmd_mcp(args) -> int:
    from .mcp_server import serve_stdio
    serve_stdio()
    return 0


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="opendive", description="OpenDive — open-source computer-use agent")
    p.add_argument("--version", action="version", version=f"OpenDive {__version__}")
    sub = p.add_subparsers(dest="cmd")

    a = sub.add_parser("app", help="open the OpenDive app window (modern web UI)")
    a.add_argument("--tk", action="store_true", help="use the classic Tk window instead of the web UI")
    a.add_argument("--browser", action="store_true", help="open in a normal browser tab (no app window)")
    a.set_defaults(fn=_cmd_app)

    wb = sub.add_parser("web", help="serve the UI on localhost (no window) — open the printed URL anywhere")
    wb.add_argument("--port", type=int, default=0, help="port (default: random free port)")
    wb.set_defaults(fn=_cmd_web)

    dk = sub.add_parser("dock", aliases=["overlay"],
                        help="floating always-on-top session bar (talk/type, stop, live status)")
    dk.add_argument("--x", type=int, default=None, help="initial window x (default 80)")
    dk.add_argument("--y", type=int, default=None, help="initial window y (default 80)")
    dk.add_argument("--provider", default="")
    dk.add_argument("--model", default="")
    dk.add_argument("--desktop", default="")
    dk.set_defaults(fn=_cmd_dock)

    ins = sub.add_parser("install", help="install OpenDive as a desktop app (launcher, icons, app bundle)")
    ins.add_argument("--status", action="store_true", help="show what is installed")
    ins.add_argument("--uninstall", action="store_true", help="remove launcher entries")
    ins.set_defaults(fn=_cmd_install)

    vo = sub.add_parser("voice", help="voice input: status, push-to-talk, or continuous listening")
    vo_sub = vo.add_subparsers(dest="voice_cmd")
    vst = vo_sub.add_parser("status", help="microphone + speech engine availability")
    vst.set_defaults(fn=_cmd_voice)
    vta = vo_sub.add_parser("talk", help="push-to-talk: speak one goal (--run to execute it)")
    vta.add_argument("--run", action="store_true", help="execute the transcribed goal immediately")
    vta.add_argument("--provider", default="")
    vta.add_argument("--run-model", default="")
    vta.add_argument("--desktop", default="")
    vta.set_defaults(fn=_cmd_voice)
    vli = vo_sub.add_parser("listen", help="continuous dictation (wake word: hey dive)")
    vli.set_defaults(fn=_cmd_voice)
    for sp in (vst, vta, vli):
        sp.add_argument("--engine", default="", help="auto|faster-whisper|whisper-cpp|vosk|ollama|openai-compatible")
        sp.add_argument("--model", default="", help="STT model (whisper size, ggml path, ollama tag, or whisper-1)")
        sp.add_argument("--lang", default="", help="language code (default en)")
        sp.add_argument("--base-url", default="", help="STT endpoint override")
    vo.set_defaults(fn=_cmd_voice)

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
    r.add_argument("--frame-max-side", type=int, default=1280, help="downscale frames to at most this px before sending to the model (speed lever for small local VLMs; 0 = original size)")
    r.add_argument("--frame-format", default="JPEG", choices=["JPEG", "PNG"], help="frame encoding sent to the model (JPEG is faster/smaller)")
    r.set_defaults(fn=_cmd_run)

    pv = sub.add_parser("providers", help="list all supported providers and key status")
    pv.set_defaults(fn=_cmd_providers)

    loc = sub.add_parser("local", help="local model runtimes: discover, install small vision models, serve GGUFs")
    loc_sub = loc.add_subparsers(dest="local_cmd")
    ls = loc_sub.add_parser("status", help="what local runtimes/models are available")
    ls.set_defaults(fn=_cmd_local)
    li = loc_sub.add_parser("install", help="pull a small vision model via Ollama (fast|balanced|gemma|llava|tiny|<tag>)")
    li.add_argument("target", nargs="?", default="fast")
    li.set_defaults(fn=_cmd_local)
    lv = loc_sub.add_parser("serve", help="serve a GGUF file with llama.cpp/vLLM on localhost")
    lv.add_argument("model_path", help="path to a .gguf model file")
    lv.add_argument("--port", type=int, default=8080)
    lv.add_argument("--ctx-size", type=int, default=8192)
    lv.add_argument("--gpu-layers", type=int, default=999)
    lv.set_defaults(fn=_cmd_local)
    lr = loc_sub.add_parser("recommend", help="recommend a small local model (optionally for a given tag)")
    lr.add_argument("model", nargs="?", default="")
    lr.set_defaults(fn=_cmd_local)
    loc.set_defaults(fn=_cmd_local)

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
