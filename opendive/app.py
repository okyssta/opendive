"""OpenDive desktop app — a small, clean window (Tkinter, stdlib only).

    opendive app            # or: opendive-gui

One window, five things:
  Goal        — type what you want in plain words
  Model       — provider + model pickers (50+ providers, local first)
  Preview     — live view of the desktop the agent sees
  Activity    — narration + every action, as it happens
  Controls    — Run / Stop, screenshot, and safety approvals inline

Everything runs off the Tk main thread: the agent loop runs in a worker
thread and posts events through a queue; approvals wait on an Event so
the safety gate still fails closed. The controller (`AppController`)
is GUI-free and fully unit-tested; `TkApp` is a thin view over it.

Headless safety: if no display is available, `run_app` prints how to run
one (`Xvfb`, SSH X-forwarding, or a desktop session) and exits 2 —
never a traceback.
"""
from __future__ import annotations

import queue
import threading
import time
from dataclasses import dataclass, field

from . import __version__
from .actions import Action
from .agent import Agent
from .config import Config
from .desktop import load_desktop
from .local_models import LocalRuntimeManager
from .providers import list_providers, load_provider
from .safety import SafetyGate, Verdict
from .voice import Transcriber, VoiceSession, voice_status


# ---------------------------------------------------------------------------
# Controller (GUI-free, testable)
# ---------------------------------------------------------------------------

@dataclass
class AppState:
    provider: str = "demo"
    model: str = ""
    desktop: str = "fake"
    goal: str = ""
    running: bool = False
    last_status: str = "idle"
    last_message: str = ""
    steps: int = 0
    actions_executed: int = 0
    activity: list = field(default_factory=list)   # list[(kind, text)]
    local_status: dict = field(default_factory=dict)
    frame_seq: int = 0
    voice_mode: str = "off"          # off | ptt | continuous
    voice_level: float = 0.0
    last_transcript: str = ""


class AppController:
    """Owns one run at a time. All GUI widgets talk only to this."""

    def __init__(self, on_event=None, voice_session: VoiceSession | None = None):
        self.on_event = on_event or (lambda event, **kw: None)
        self.state = AppState()
        self.events: queue.Queue = queue.Queue()
        self._agent: Agent | None = None
        self._thread: threading.Thread | None = None
        self._approval_event = threading.Event()
        self._approval_answer = False
        self._desktop_preview = None  # cached desktop for previews
        self._voice = voice_session or VoiceSession(
            transcriber=Transcriber(),
            on_transcript=self._on_voice_transcript,
            on_wake=lambda: self._emit("voice_wake"),
            on_stop_requested=self._on_voice_stop,
            on_error=lambda msg: self._emit("voice_error", text=msg),
            on_level=lambda lvl: setattr(self.state, "voice_level", lvl),
        )

    # -- events ---------------------------------------------------------
    def _emit(self, event, **kw):
        self.events.put((event, kw))
        try:
            self.on_event(event, **kw)
        except Exception:
            pass

    def drain_events(self) -> list:
        out = []
        while True:
            try:
                out.append(self.events.get_nowait())
            except queue.Empty:
                return out

    # -- settings -------------------------------------------------------
    def set_provider(self, name: str):
        self.state.provider = name

    def set_model(self, model: str):
        self.state.model = model

    def set_desktop(self, name: str):
        self.state.desktop = name

    def refresh_local_status(self) -> dict:
        mgr = LocalRuntimeManager()
        st = mgr.status()
        self.state.local_status = st.to_dict()
        self._emit("local_status", status=self.state.local_status)
        return self.state.local_status

    # -- preview --------------------------------------------------------
    def _desktop_obj(self):
        """One desktop object shared by the preview and the agent run, so
        the preview shows exactly what the agent sees and does."""
        if self._desktop_preview is None or getattr(self._desktop_preview, "name", None) != self.state.desktop:
            self._desktop_preview = load_desktop(self.state.desktop)
        return self._desktop_preview

    def preview_frame(self):
        """Current desktop frame (PIL image) for the preview pane."""
        return self._desktop_obj().screenshot()

    # -- run lifecycle ----------------------------------------------------
    def start(self, goal: str) -> bool:
        goal = (goal or "").strip()
        if not goal:
            self._emit("say", text="Type a goal first.")
            return False
        if self.state.running:
            return False
        self.state.goal = goal
        self.state.running = True
        self.state.last_status = "running"
        self.state.steps = 0
        self.state.actions_executed = 0
        self.state.activity.append(("goal", goal))

        cfg = Config.load(provider=self.state.provider, model=self.state.model,
                          desktop=self.state.desktop)
        try:
            provider = load_provider(cfg.provider, model=cfg.model, base_url=cfg.base_url)
            desktop = self._desktop_obj()
        except Exception as e:
            self.state.running = False
            self.state.last_status = "error"
            self.state.last_message = f"{type(e).__name__}: {e}"
            self._emit("say", text=self.state.last_message)
            self._emit("finished", status="error", message=self.state.last_message)
            return False

        def _confirm(actions, verdict):
            # Blocks the worker thread until the GUI answers (or times out
            # fail-closed). Default deny with a 60s window.
            self._approval_answer = False
            self._approval_event.clear()
            self._emit("approval_requested", actions=[a.to_dict() for a in actions],
                       level=verdict.level, reason=verdict.reason)
            if not self._approval_event.wait(timeout=60):
                return False
            return bool(self._approval_answer)

        safety = SafetyGate(confirm_fn=_confirm)
        agent = Agent(desktop, provider, cfg, safety=safety, on_event=self._agent_event)
        self._agent = agent
        self._thread = threading.Thread(target=self._run_worker, args=(agent, goal, cfg),
                                        daemon=True, name="opendive-app-run")
        self._thread.start()
        self._emit("started", goal=goal)
        return True

    def _run_worker(self, agent: Agent, goal: str, cfg: Config):
        try:
            result = agent.run(goal)
            self.state.steps = result.steps
            self.state.actions_executed = result.actions_executed
            self.state.last_status = result.status
            self.state.last_message = result.message
            self._emit("say", text=result.message)
        except Exception as e:  # never die silently in a thread
            self.state.last_status = "error"
            self.state.last_message = f"{type(e).__name__}: {e}"
            self._emit("say", text=self.state.last_message)
        finally:
            self.state.running = False
            self._emit("finished", status=self.state.last_status, message=self.state.last_message)

    def _agent_event(self, event, **kw):
        if event == "thinking":
            self.state.steps = kw.get("step", self.state.steps)
        elif event == "say":
            self.state.activity.append(("say", kw.get("text", "")))
        elif event == "action":
            a = kw.get("action", {})
            self.state.actions_executed += 1
            detail = a.get("text") or (f"({a.get('x')},{a.get('y')})" if a.get("x") is not None else "")
            self.state.activity.append(("action", f"{a.get('kind')} {detail}".rstrip()))
        elif event == "blocked":
            self.state.activity.append(("blocked", str(kw.get("actions"))))
        self._emit(event, **kw)

    def stop(self):
        if self._agent is not None:
            self._agent.interrupt()
        self._approval_answer = False
        self._approval_event.set()

    def answer_approval(self, allowed: bool):
        self._approval_answer = bool(allowed)
        self._approval_event.set()

    # -- voice ------------------------------------------------------------
    def voice_status(self) -> dict:
        return voice_status()

    def push_to_talk(self) -> str:
        """Block until the utterance is transcribed; fills the goal box."""
        self.state.voice_mode = "ptt"
        text = self._voice.push_to_talk()
        self.state.voice_mode = "off"
        if text:
            self.state.goal = text
            self.state.last_transcript = text
        return text

    def start_listening(self):
        self.state.voice_mode = "continuous"
        self._voice.start_continuous()
        self._emit("voice_listening", mode="continuous")

    def stop_listening(self):
        self._voice.stop_continuous()
        self.state.voice_mode = "off"

    def _on_voice_transcript(self, text: str):
        self.state.last_transcript = text
        self.state.goal = text
        self.state.activity.append(("voice", text))
        self._emit("voice_transcript", text=text)
        # Spoken goal goes straight to the goal box; the user presses Run
        # (or says "hey dive … run" naturally in continuous mode — the
        # transcript still lands in the box for one-click confirmation,
        # so voice never bypasses the safety gate).

    def _on_voice_stop(self):
        self._emit("voice_stop")
        self.stop()

    # -- local models -----------------------------------------------------
    def install_local_model(self, target: str = "fast") -> dict:
        """One-click install (blocking; call from a worker thread in a GUI)."""
        mgr = LocalRuntimeManager()
        result = mgr.install(target, stream_output=False)
        self._emit("local_install", result=result)
        self.refresh_local_status()
        return result


def available_providers_for_gui() -> list[dict]:
    """Provider rows for the picker: name, models, key status."""
    rows = []
    for p in list_providers():
        rows.append({
            "name": p["name"],
            "default_model": p["default_model"],
            "key_set": p["key_set"],
            "note": p["note"],
        })
    return rows


# ---------------------------------------------------------------------------
# Tk view (thin; only built when a display exists)
# ---------------------------------------------------------------------------

def _tk_available() -> tuple[bool, str]:
    try:
        import tkinter  # noqa: F401
    except Exception as e:
        return False, f"tkinter unavailable ({e})"
    import os
    if not (os.environ.get("DISPLAY") or os.environ.get("WAYLAND_DISPLAY")) and os.name != "nt":
        return False, "no DISPLAY/WAYLAND_DISPLAY (headless host)"
    return True, ""


class TkApp:
    def __init__(self, controller: AppController | None = None):
        import tkinter as tk
        from tkinter import messagebox, scrolledtext, ttk

        self.tk = tk
        self.controller = controller or AppController()
        self.root = tk.Tk(className="OpenDive")
        self.root.title(f"OpenDive {__version__}")
        self.root.geometry("780x610")
        self.root.minsize(560, 420)
        try:
            from .theme import apply_dark_ttk

            apply_dark_ttk(self.root)
        except Exception:
            pass
        self._set_icon()
        self._photo = None
        self._pending_frame = None
        self._alive = True
        self.root.bind("<Destroy>", self._on_destroy, add="+")

        pad = {"padx": 8, "pady": 4}
        top = ttk.Frame(self.root)
        top.pack(fill="x", **pad)

        ttk.Label(top, text="Goal").pack(anchor="w")
        self.goal_var = tk.StringVar()
        goal_entry = ttk.Entry(top, textvariable=self.goal_var)
        goal_entry.pack(fill="x")
        goal_entry.bind("<Return>", lambda _e: self._on_run())
        self.goal_entry = goal_entry

        row = ttk.Frame(top)
        row.pack(fill="x", pady=(6, 0))
        providers = available_providers_for_gui()
        self.provider_names = [p["name"] for p in providers]
        self.provider_var = tk.StringVar(value=self.controller.state.provider)
        ttk.Label(row, text="Provider").pack(side="left")
        self.provider_combo = ttk.Combobox(row, textvariable=self.provider_var,
                                           values=self.provider_names, width=18, state="readonly")
        self.provider_combo.pack(side="left", padx=(4, 12))
        self.provider_combo.bind("<<ComboboxSelected>>", self._on_provider_change)

        self.model_var = tk.StringVar()
        ttk.Label(row, text="Model").pack(side="left")
        self.model_entry = ttk.Entry(row, textvariable=self.model_var, width=26)
        self.model_entry.pack(side="left", padx=(4, 12))

        self.desktop_var = tk.StringVar(value=self.controller.state.desktop)
        ttk.Label(row, text="Desktop").pack(side="left")
        ttk.Combobox(row, textvariable=self.desktop_var, values=["fake", "pyautogui"],
                     width=10, state="readonly").pack(side="left", padx=(4, 12))

        btns = ttk.Frame(top)
        btns.pack(fill="x", pady=(6, 0))
        self.run_btn = ttk.Button(btns, text="Run", command=self._on_run)
        self.run_btn.pack(side="left")
        self.stop_btn = ttk.Button(btns, text="Stop", command=self._on_stop, state="disabled")
        self.stop_btn.pack(side="left", padx=(6, 0))
        ttk.Button(btns, text="Screenshot", command=self._on_screenshot).pack(side="left", padx=(6, 0))
        ttk.Button(btns, text="Install fast local model", command=self._on_install).pack(side="left", padx=(6, 0))
        self.mic_btn = ttk.Button(btns, text="🎤 Talk", command=self._on_talk)
        self.mic_btn.pack(side="left", padx=(6, 0))
        self.listen_btn = ttk.Button(btns, text="👂 Listen", command=self._on_listen)
        self.listen_btn.pack(side="left", padx=(6, 0))
        self.voice_var = tk.StringVar(value="")
        ttk.Label(btns, textvariable=self.voice_var).pack(side="left", padx=(6, 0))
        self.status_var = tk.StringVar(value="Idle. Pick a provider, type or talk a goal, press Run.")
        status_row = ttk.Frame(top)
        status_row.pack(fill="x", **pad)
        ttk.Label(status_row, textvariable=self.status_var, anchor="w").pack(fill="x")

        # preview + activity side by side
        mid = ttk.Frame(self.root)
        mid.pack(fill="both", expand=True, **pad)
        left = ttk.Frame(mid)
        left.pack(side="left", fill="both", expand=True)
        ttk.Label(left, text="Screen").pack(anchor="w")
        self.preview = ttk.Label(left, text="(preview appears here)")
        self.preview.pack(fill="both", expand=True)

        right = ttk.Frame(mid)
        right.pack(side="left", fill="both", expand=True, padx=(8, 0))
        ttk.Label(right, text="Activity").pack(anchor="w")
        self.log = scrolledtext.ScrolledText(right, height=12, state="disabled", wrap="word",
                                             bg="#0b0e15", fg="#e9edf7",
                                             insertbackground="#e9edf7", relief="flat",
                                             highlightthickness=1, highlightbackground="#1f2636",
                                             padx=8, pady=6)
        self.log.pack(fill="both", expand=True)

        self.root.bind("<Escape>", lambda _e: self._on_stop())
        self.root.after(150, self._poll)
        self._refresh_model_hint()
        self.refresh_preview()

    def _set_icon(self):
        """Window icon + taskbar/dock icon from opendive/assets."""
        try:
            from .icon import tk_icon_images

            icons = tk_icon_images(self.root)
            if icons:
                self.root.iconphoto(True, *icons)
            return icons
        except Exception:
            return []

    def _on_destroy(self, event=None):
        # Destroy bubbles up from child widgets; only the root window counts.
        if event is not None and getattr(event, "widget", None) is not self.root:
            return
        self._alive = False

    # -- widget callbacks -------------------------------------------------
    def _on_provider_change(self, _event=None):
        name = self.provider_var.get()
        self.controller.set_provider(name)
        self._refresh_model_hint()

    def _refresh_model_hint(self):
        name = self.provider_var.get()
        for p in available_providers_for_gui():
            if p["name"] == name:
                if p["default_model"] and not self.model_var.get():
                    self.model_var.set(p["default_model"])
                self.status_var.set(
                    f"{name}: {'key set' if p['key_set'] else 'no key yet'}"
                    + (f" — {p['note']}" if p["note"] else ""))
                return

    def _on_run(self):
        self.controller.set_model(self.model_var.get().strip())
        self.controller.set_provider(self.provider_var.get())
        self.controller.set_desktop(self.desktop_var.get())
        if self.controller.start(self.goal_var.get()):
            self.run_btn.config(state="disabled")
            self.stop_btn.config(state="normal")
            self.status_var.set("Running… (Esc or Stop to interrupt)")

    def _on_stop(self):
        self.controller.stop()

    def _on_screenshot(self):
        self.refresh_preview()
        self._log("say", "Screenshot captured.")

    def _on_install(self):
        self.status_var.set("Installing qwen2.5vl:3b via Ollama… (one click, a few minutes on first run)")
        threading.Thread(target=self._install_worker, daemon=True).start()

    def _on_talk(self):
        self.voice_var.set("🎤 Listening… speak now")
        threading.Thread(target=self._talk_worker, daemon=True).start()

    def _talk_worker(self):
        text = self.controller.push_to_talk()
        def done():
            if text:
                self.goal_var.set(text)
                self.voice_var.set(f"🎤 “{text[:60]}”")
                self._log("voice", text)
            else:
                self.voice_var.set("🎤 (no speech heard)")
        self.root.after(0, done)

    def _on_listen(self):
        if self.controller.state.voice_mode == "continuous":
            self.controller.stop_listening()
            self.listen_btn.config(text="👂 Listen")
            self.voice_var.set("")
        else:
            self.controller.start_listening()
            self.listen_btn.config(text="🔴 Listening")
            self.voice_var.set('Say "hey dive …" to dictate a goal')

    def _install_worker(self):
        result = self.controller.install_local_model("fast")
        self.root.after(0, lambda: self.status_var.set(
            "Local model ready." if result.get("ok") else f"Install failed: {result.get('error', '?')}"))

    # -- rendering ----------------------------------------------------------
    def _log(self, kind, text):
        self.log.config(state="normal")
        prefix = {"goal": "🎯 ", "say": "💬 ", "action": "▸ ", "blocked": "⛔ ", "voice": "🎤 "}.get(kind, "• ")
        self.log.insert("end", f"{prefix}{text}\n")
        self.log.see("end")
        self.log.config(state="disabled")

    def refresh_preview(self):
        from tkinter import PhotoImage

        try:
            from PIL import ImageTk

            img = self.controller.preview_frame()
            self._photo = ImageTk.PhotoImage(img)
            self.preview.config(image=self._photo, text="")
        except Exception:
            try:
                from PIL import Image

                img = self.controller.preview_frame()
                tmp = img.copy()
                tmp.thumbnail((520, 340))
                import io

                buf = io.BytesIO()
                tmp.save(buf, format="PNG")
                self._photo = PhotoImage(data=buf.getvalue())
                self.preview.config(image=self._photo, text="")
            except Exception as e:
                self.preview.config(text=f"(preview unavailable: {e})")

    def _poll(self):
        for event, kw in self.controller.drain_events():
            if event == "say":
                self._log("say", kw.get("text", ""))
            elif event == "action":
                a = kw.get("action", {})
                detail = a.get("text") or (f"({a.get('x')},{a.get('y')})" if a.get("x") is not None else "")
                self._log("action", f"{a.get('kind')} {detail}".rstrip())
                self.refresh_preview()
            elif event == "blocked":
                self._log("blocked", str(kw.get("actions")))
            elif event == "approval_requested":
                self._ask_approval(kw)
            elif event == "finished":
                self.run_btn.config(state="normal")
                self.stop_btn.config(state="disabled")
                self.status_var.set(f"[{kw.get('status')}] {kw.get('message', '')}")
                self.refresh_preview()
            elif event == "started":
                self._log("goal", kw.get("goal", ""))
            elif event == "voice_transcript":
                self.goal_var.set(kw.get("text", ""))
                self.voice_var.set(f"🎤 “{kw.get('text', '')[:60]}”")
                self._log("voice", kw.get("text", ""))
            elif event == "voice_wake":
                self.voice_var.set("🎤 Heard you — speak your goal…")
            elif event == "voice_stop":
                self._log("say", "Heard “stop” — run interrupted.")
            elif event == "voice_error":
                self.voice_var.set(f"🎤 {kw.get('text', '')[:80]}")
                self._log("blocked", kw.get("text", ""))
        if getattr(self, "_alive", True):
            try:
                self.root.after(150, self._poll)
            except Exception:  # window already destroyed
                self._alive = False

    def _ask_approval(self, kw):
        from tkinter import messagebox

        desc = "; ".join(a.get("kind", "?") + (f" {a['text']!r}" if a.get("text") else "")
                         for a in kw.get("actions", []))
        ok = messagebox.askyesno("OpenDive — approval needed",
                                 f"{kw.get('level', '?')} action:\n{desc}\n\nAllow it?")
        self.controller.answer_approval(ok)

    def mainloop(self):
        self.root.mainloop()


def run_app(controller: AppController | None = None) -> int:
    """Launch the windowed app. Returns 2 with guidance when headless."""
    ok, why = _tk_available()
    if not ok:
        print("OpenDive app needs a display.")
        print(f"  {why}")
        print("  On a server: xvfb-run -a opendive app   (or use the CLI: opendive run …)")
        print("  On your desktop: just run `opendive app` in a terminal with a session.")
        return 2
    app = TkApp(controller)
    app.mainloop()
    return 0


def main(argv=None) -> int:
    return run_app()
