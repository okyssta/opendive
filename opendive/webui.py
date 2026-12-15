"""Local web UI for OpenDive — the default app window.

A polished single-page interface (dark, minimal, Skydive-like) served by
OpenDive's own stdlib HTTP server on 127.0.0.1, opened in a chromeless
app window (`chromium --app=…`) when a Chromium-family browser exists,
via pywebview if installed, or in the default browser.

    opendive web              # serve only, print the URL
    opendive app              # serve + open the app window
    opendive app --tk         # classic Tk window (still available)

Design goals:
  - no external assets, no CDN, no fonts fetched — one bundled HTML file
  - antialiased system fonts and CSS (the Tk build here lacks Xft; the
    browser stack gives a modern look everywhere)
  - same controller as the Tk app: same providers, safety gate,
    approvals, voice, local models
  - closes with the window: the page pings /api/ping; no ping for 15 s
    after the first one shuts the server down (leaving no orphan)

API (all JSON except /api/frame.jpg):
  GET  /                 UI
  GET  /api/state        {provider, model, desktop, running, status,
                          say, activity[], providers[], approval,
                          listening, install, version, voice_note}
  GET  /api/frame.jpg    current desktop frame (JPEG)
  POST /api/run          {goal}
  POST /api/stop
  POST /api/settings     {provider, model, desktop}
  POST /api/approve      {allow: bool}
  POST /api/voice        raw audio body (webm/wav) -> {text} | {error}
  POST /api/install      pull the recommended local VLM (Ollama)
  POST /api/listen       {on: bool} continuous wake-word listening
  POST /api/clear        clear the activity feed
  GET  /api/ping         liveness (watchdog)
"""
from __future__ import annotations

import io
import json
import os
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlparse

from . import __version__
from .app import AppController
from .providers import list_providers
from .voice import Transcriber

WEB_DIR = Path(__file__).resolve().parent / "web"


def _jpeg_frame(img, width: int = 1100, quality: int = 82) -> bytes:
    from PIL import Image

    if img.width > width:
        h = int(img.height * width / img.width)
        img = img.resize((width, h), Image.LANCZOS)
    buf = io.BytesIO()
    img.convert("RGB").save(buf, format="JPEG", quality=quality)
    return buf.getvalue()


def _to_wav(data: bytes) -> bytes:
    """Return 16 kHz mono WAV bytes; convert browser audio via ffmpeg."""
    if data[:4] == b"RIFF":
        return data
    ffmpeg = shutil.which("ffmpeg")
    if not ffmpeg:
        raise RuntimeError("received non-WAV audio and ffmpeg is not installed to convert it")
    p = subprocess.run(
        [ffmpeg, "-y", "-i", "pipe:0", "-ar", "16000", "-ac", "1", "-f", "wav", "pipe:1"],
        input=data, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, timeout=60, check=False)
    if p.returncode != 0 or len(p.stdout) < 44:
        raise RuntimeError("could not decode recorded audio")
    return p.stdout


class OpenDiveWeb:
    """Stateful bridge between the HTTP API and an AppController."""

    def __init__(self, controller: AppController | None = None,
                 watchdog: bool = True, watchdog_timeout: float = 15.0):
        self.controller = controller or AppController()
        self.watchdog = watchdog
        self.watchdog_timeout = watchdog_timeout
        self.last_ping = 0.0
        self.seen_ping = False
        self.approval: dict | None = None
        self.say = ""
        self.listening = False
        self.install: dict = {"running": False}
        self._stop = threading.Event()
        self._drain = threading.Thread(target=self._drain_loop, daemon=True, name="opendive-web-drain")
        self._drain.start()
        if watchdog:
            threading.Thread(target=self._watchdog_loop, daemon=True, name="opendive-web-watch").start()

    # -- background -------------------------------------------------------
    def _drain_loop(self):
        while not self._stop.is_set():
            for event, kw in self.controller.drain_events():
                if event == "say":
                    self.say = kw.get("text", "") or ""
                elif event == "approval_requested":
                    self.approval = {
                        "actions": kw.get("actions", []),
                        "level": kw.get("level", "sensitive"),
                        "reason": kw.get("reason", ""),
                    }
                elif event == "finished":
                    self.approval = None
                    if kw.get("message"):
                        self.say = kw["message"]
            time.sleep(0.08)

    def _watchdog_loop(self):
        while not self._stop.is_set() and not self.seen_ping:
            time.sleep(0.25)
        # only enforce after the UI has actually loaded and pinged once
        while not self._stop.is_set():
            time.sleep(1.0)
            if self.seen_ping and time.time() - self.last_ping > self.watchdog_timeout:
                self.request_shutdown()
                return

    def request_shutdown(self):
        self._stop.set()
        server = getattr(self, "server", None)
        if server is not None:
            threading.Thread(target=server.shutdown, daemon=True).start()

    def close(self):
        self._stop.set()

    # -- state ------------------------------------------------------------
    def state(self) -> dict:
        st = self.controller.state
        vs = self.controller.voice_status() if hasattr(self.controller, "voice_status") else {}
        return {
            "version": __version__,
            "provider": st.provider,
            "model": st.model,
            "desktop": st.desktop,
            "running": st.running,
            "status": st.last_status,
            "message": st.last_message,
            "say": self.say or st.last_message or "",
            "steps": st.steps,
            "actions": st.actions_executed,
            "activity": [{"kind": k, "text": t} for k, t in st.activity][-200:],
            "providers": [{"name": p["name"], "default_model": p["default_model"], "key_set": p["key_set"]}
                          for p in list_providers()],
            "approval": self.approval,
            "listening": self.listening,
            "install": self.install,
            "voice_note": self._voice_note(vs),
        }

    @staticmethod
    def _voice_note(vs: dict) -> str:
        if not vs:
            return ""
        engine = vs.get("preferred_engine", "?")
        if not vs.get("capture_available"):
            return f"voice: no microphone — pip install 'opendive[voice]'"
        return f"voice: {engine}"

    # -- actions ------------------------------------------------------------
    def start(self, goal: str) -> dict:
        ok = self.controller.start(goal)
        return {"ok": ok}

    def stop(self) -> dict:
        self.controller.stop()
        return {"ok": True}

    def settings(self, provider: str | None, model: str | None, desktop: str | None) -> dict:
        if provider:
            self.controller.set_provider(provider)
        if model is not None:
            self.controller.set_model(model)
        if desktop in ("fake", "pyautogui"):
            self.controller.set_desktop(desktop)
        return {"ok": True}

    def approve(self, allow: bool) -> dict:
        self.controller.answer_approval(bool(allow))
        self.approval = None
        return {"ok": True}

    def transcribe(self, audio: bytes) -> dict:
        try:
            wav = _to_wav(audio)
            text = Transcriber().transcribe(wav)
            return {"text": text or ""}
        except Exception as e:
            return {"error": f"{type(e).__name__}: {e}"}

    def install_local(self) -> dict:
        if self.install.get("running"):
            return {"ok": False, "error": "install already running"}
        self.install = {"running": True}

        def work():
            from .local_models import LocalRuntimeManager

            try:
                res = LocalRuntimeManager().install("fast", stream_output=False)
                self.install = {"running": False, "ok": bool(res.get("ok")),
                                "error": res.get("error"), "tag": res.get("tag")}
                if res.get("ok"):
                    self.install_update_provider()
            except Exception as e:
                self.install = {"running": False, "ok": False, "error": f"{type(e).__name__}: {e}"}

        threading.Thread(target=work, daemon=True, name="opendive-web-install").start()
        return {"ok": True, "started": True}

    def install_update_provider(self):
        # after installing qwen2.5vl:3b, preselect ollama so "Run" just works
        try:
            self.controller.set_provider("ollama")
            self.controller.set_model("qwen2.5vl:3b")
        except Exception:
            pass

    def listen(self, on: bool) -> dict:
        if on:
            self.controller.start_listening()
        else:
            self.controller.stop_listening()
        self.listening = bool(on)
        return {"ok": True}

    def clear(self) -> dict:
        self.controller.state.activity.clear()
        return {"ok": True}


class _Handler(BaseHTTPRequestHandler):
    web: OpenDiveWeb  # set on the subclass via make_server
    server_version = "OpenDive"

    def log_message(self, fmt, *args):  # keep stderr clean
        return

    # -- helpers ------------------------------------------------------------
    def _send(self, code: int, body: bytes, ctype: str = "application/json"):
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        try:
            self.wfile.write(body)
        except (BrokenPipeError, ConnectionResetError):
            pass

    def _json(self, obj, code: int = 200):
        self._send(code, json.dumps(obj).encode("utf-8"))

    def _body(self) -> bytes:
        n = int(self.headers.get("Content-Length") or 0)
        return self.rfile.read(n) if n > 0 else b""

    def _json_body(self) -> dict:
        raw = self._body()
        if not raw:
            return {}
        try:
            data = json.loads(raw.decode("utf-8"))
            return data if isinstance(data, dict) else {}
        except Exception:
            return {}

    # -- routes ---------------------------------------------------------------
    def do_GET(self):
        path = urlparse(self.path).path
        web = self.web
        if path in ("/", "/index.html"):
            try:
                html = (WEB_DIR / "index.html").read_bytes()
            except OSError:
                self._json({"error": "UI file missing"}, 500)
                return
            self._send(200, html, "text/html; charset=utf-8")
        elif path == "/api/state":
            self._json(web.state())
        elif path == "/api/frame.jpg":
            try:
                img = web.controller.preview_frame()
                self._send(200, _jpeg_frame(img), "image/jpeg")
            except Exception as e:
                self._json({"error": str(e)}, 503)
        elif path == "/api/ping":
            web.last_ping = time.time()
            web.seen_ping = True
            self._json({"ok": True})
        elif path == "/favicon.ico":
            ico = WEB_DIR.parent / "assets" / "icon-64.png"
            if ico.exists():
                self._send(200, ico.read_bytes(), "image/png")
            else:
                self._json({"error": "no icon"}, 404)
        else:
            self._json({"error": "not found"}, 404)

    def do_POST(self):
        path = urlparse(self.path).path
        web = self.web
        if path == "/api/run":
            data = self._json_body()
            self._json(web.start(str(data.get("goal") or "")))
        elif path == "/api/stop":
            self._json(web.stop())
        elif path == "/api/settings":
            data = self._json_body()
            self._json(web.settings(data.get("provider"), data.get("model"), data.get("desktop")))
        elif path == "/api/approve":
            self._json(web.approve(bool(self._json_body().get("allow"))))
        elif path == "/api/voice":
            audio = self._body()
            self._json(web.transcribe(audio))
        elif path == "/api/install":
            self._json(web.install_local())
        elif path == "/api/listen":
            self._json(web.listen(bool(self._json_body().get("on"))))
        elif path == "/api/clear":
            self._json(web.clear())
        else:
            self._json({"error": "not found"}, 404)


class _Server(ThreadingHTTPServer):
    daemon_threads = True
    allow_reuse_address = True


def make_server(web: OpenDiveWeb, port: int = 0) -> _Server:
    handler = type("Handler", (_Handler,), {"web": web})
    srv = _Server(("127.0.0.1", port), handler)
    web.server = srv
    return srv


# ---------------------------------------------------------------------------
# Browser / window launching
# ---------------------------------------------------------------------------

_CHROMIUM_CANDIDATES = (
    "chromium", "chromium-browser", "google-chrome", "google-chrome-stable",
    "microsoft-edge", "microsoft-edge-stable", "brave-browser", "vivaldi",
)
_MAC_APPS = (
    "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome",
    "/Applications/Chromium.app/Contents/MacOS/Chromium",
    "/Applications/Microsoft Edge.app/Contents/MacOS/Microsoft Edge",
    "/Applications/Brave Browser.app/Contents/MacOS/Brave Browser",
)


def find_app_window_browser() -> str | None:
    """A Chromium-family browser binary usable for a chromeless app window."""
    for name in _CHROMIUM_CANDIDATES:
        p = shutil.which(name)
        if p:
            return p
    if sys.platform == "darwin":
        for p in _MAC_APPS:
            if os.path.exists(p):
                return p
    return None


def _launch_app_window(browser: str, url: str, title: str = "OpenDive") -> subprocess.Popen | None:
    profile = os.path.join(tempfile.gettempdir(), "opendive-app-profile")
    args = [browser, f"--app={url}", "--window-size=1240,820",
            f"--user-data-dir={profile}", "--no-first-run", "--no-default-browser-check",
            "--disable-features=Translate,MediaRouter", "--class=OpenDive"]
    try:
        return subprocess.Popen(args, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    except Exception:
        return None


def serve(port: int = 0, controller: AppController | None = None,
          open_window: bool = True, watchdog: bool = True,
          force_browser_tab: bool = False) -> int:
    """Serve the UI and (optionally) open it; blocks until shut down."""
    web = OpenDiveWeb(controller, watchdog=watchdog)
    srv = make_server(web, port)
    url = f"http://127.0.0.1:{srv.server_address[1]}/"
    thread = threading.Thread(target=srv.serve_forever, daemon=True, name="opendive-web")
    thread.start()
    print(f"OpenDive UI: {url}")

    proc = None
    if open_window:
        if not force_browser_tab:
            browser = find_app_window_browser()
            if browser:
                proc = _launch_app_window(browser, url)
        if proc is None:
            webbrowser.open(url)
    try:
        while not web._stop.is_set():
            time.sleep(0.25)
    except KeyboardInterrupt:
        pass
    finally:
        web.close()
        try:
            srv.shutdown()
            srv.server_close()
        except Exception:
            pass
    return 0


def run_web_app(force_browser_tab: bool = False) -> int:
    return serve(open_window=True, force_browser_tab=force_browser_tab)


def main(argv=None) -> int:
    return run_web_app()
