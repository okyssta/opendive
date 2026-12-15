"""Skydive-style session surface: a floating, always-on-top session bar.

    opendive dock          # or: opendive overlay

What it gives you (the same shape as Skydive's on-screen session):
  - status dot (idle / running / needs approval / done / error) + one-line
    live narration of what the agent is doing
  - a text box AND a mic button in the same session (type or talk, switch
    freely; Enter or 🎤 runs the goal immediately)
  - on-screen Stop button, plus Esc-Esc to stop (Skydive's gesture)
  - draggable anywhere; double-click opens the full window (opendive app)
  - an action halo: a small top-most ring drawn at the agent's click point
    on the real screen (annotation overlay), used when the desktop is real

The bar is a thin Tk view over `AppController` (same controller the
windowed app uses), so runs are safety-gated and interruptible identically.
Headless: `run_dock()` returns 2 with guidance instead of failing.
"""
from __future__ import annotations

import subprocess
import sys
import threading
import time

from .app import AppController, _tk_available
from .theme import (
    AMBER,
    BAR_BG,
    BAR_BG2,
    BAR_LINE,
    BAR_LINE2,
    CYAN,
    FG,
    FG_DIM,
    GREEN,
    GREY,
    MUTED,
    RED,
    font as ui_font,
)

BAR_W = 660
BAR_H = 54


def status_color(state) -> str:
    if state.running:
        return CYAN
    return {
        "done": GREEN,
        "error": RED,
        "needs_user": AMBER,
        "interrupted": AMBER,
        "timeout": AMBER,
    }.get(state.last_status, GREY)


class ActionHalo:
    """Annotation overlay: a ring drawn at the action's screen position.

    Uses a borderless top-most Toplevel with `-transparentcolor` (works
    on Windows/macOS and composited X11). Where transparency is not
    available it silently does nothing rather than showing an opaque
    square over the user's work.
    """

    def __init__(self, root, size: int = 76):
        self.root = root
        self.size = size
        self._win = None
        self._canvas = None
        self._supported = True
        try:
            import tkinter as tk

            self._tk = tk
        except Exception:
            self._supported = False

    def _ensure(self):
        if not self._supported:
            return False
        if self._win is not None:
            return True
        try:
            tk = self._tk
            w = tk.Toplevel(self.root)
            w.overrideredirect(True)
            w.attributes("-topmost", True)
            try:
                w.attributes("-transparentcolor", BAR_BG)
            except Exception:
                self._supported = False
                w.destroy()
                self._win = None
                return False
            try:
                w.attributes("-alpha", 0.95)
            except Exception:
                pass
            c = tk.Canvas(w, width=self.size, height=self.size, bg=BAR_BG,
                          highlightthickness=0)
            c.pack()
            self._win, self._canvas = w, c
            return True
        except Exception:
            self._supported = False
            return False

    def show(self, x_norm: float, y_norm: float, screen_w: int, screen_h: int,
             color: str = CYAN, ms: int = 1400):
        if not self._ensure():
            return
        px = int(x_norm / 1000.0 * screen_w) - self.size // 2
        py = int(y_norm / 1000.0 * screen_h) - self.size // 2
        self._win.geometry(f"{self.size}x{self.size}+{px}+{py}")
        c = self._canvas
        c.delete("all")
        s = self.size
        c.create_oval(8, 8, s - 8, s - 8, outline=color, width=4)
        c.create_oval(s // 2 - 4, s // 2 - 4, s // 2 + 4, s // 2 + 4, fill=color, outline="")
        self._win.deiconify()
        self._win.after(ms, self.hide)

    def hide(self):
        if self._win is not None:
            try:
                self._win.withdraw()
            except Exception:
                pass

    def close(self):
        if self._win is not None:
            try:
                self._win.destroy()
            except Exception:
                pass
            self._win = None


class SessionBar:
    """The floating Skydive-style session bar."""

    def __init__(self, controller: AppController | None = None,
                 x: int | None = None, y: int | None = None):
        import tkinter as tk

        self.tk = tk
        self.controller = controller or AppController()
        self.top = tk.Toplevel() if tk._default_root else tk.Tk()
        self.top.title("OpenDive")
        self.top.configure(bg=BAR_BG)
        self.top.overrideredirect(True)
        self.top.attributes("-topmost", True)
        self.top.geometry(f"{BAR_W}x{BAR_H}+{x if x is not None else 80}+{y if y is not None else 80}")
        self._drag = {"x": 0, "y": 0}
        self._esc_at = 0.0
        self._last_say = ""
        self._halo = ActionHalo(self.top)
        self._polling = True

        self.frame = tk.Frame(self.top, bg=BAR_BG, highlightthickness=1,
                              highlightbackground=BAR_LINE)
        self.frame.pack(fill="both", expand=True)
        self.inner = tk.Frame(self.frame, bg=BAR_BG)
        self.inner.pack(fill="both", expand=True, padx=10, pady=8)

        self.dot = tk.Canvas(self.inner, width=14, height=14, bg=BAR_BG, highlightthickness=0)
        self.dot.pack(side="left", padx=(4, 6))
        self._dot_id = self.dot.create_oval(3, 3, 11, 11, fill=GREY, outline="")

        self.status = tk.Label(self.inner, text="OpenDive", bg=BAR_BG, fg=FG_DIM,
                               font=ui_font(self.top, 11), anchor="w")
        self.status.pack(side="left", padx=(0, 12))

        self.entry = tk.Entry(self.inner, bg=BAR_BG2, fg=FG, insertbackground=FG,
                              relief="flat", font=ui_font(self.top, 12),
                              highlightthickness=1, highlightbackground=BAR_LINE2,
                              highlightcolor=CYAN)
        self.entry.pack(side="left", fill="x", expand=True, padx=(0, 8))
        self.entry.bind("<Return>", lambda _e: self._on_run())

        bf = ui_font(self.top, 10, bold=True)
        self.mic = tk.Button(self.inner, text="TALK", command=self._on_talk, bg="#1a2334", fg=FG,
                             activebackground="#243149", activeforeground=FG, relief="flat",
                             bd=0, font=bf, cursor="hand2", padx=12, pady=6,
                             highlightthickness=0)
        self.mic.pack(side="left", padx=(0, 6))
        self.stop_btn = tk.Button(self.inner, text="STOP", command=self._on_stop, bg="#2a1620", fg=RED,
                                  activebackground="#3a1d2a", activeforeground=RED, relief="flat",
                                  bd=0, font=bf, cursor="hand2", padx=12, pady=6,
                                  highlightthickness=0)
        self.stop_btn.pack(side="left", padx=(0, 6))
        self.open_btn = tk.Button(self.inner, text="OPEN", command=self._open_app, bg=BAR_BG, fg=MUTED,
                                  activebackground=BAR_BG2, activeforeground=FG, relief="flat",
                                  bd=0, font=bf, cursor="hand2", padx=12, pady=6,
                                  highlightthickness=0)
        self.open_btn.pack(side="left")

        for w in (self.frame, self.inner, self.status, self.dot):
            w.bind("<Button-1>", self._start_drag)
            w.bind("<B1-Motion>", self._drag_move)
            w.bind("<Double-Button-1>", lambda _e: self._open_app())

        self.top.bind("<Escape>", self._on_escape)
        self.top.bind_all("<Escape>", self._on_escape)
        self._render()
        self._poll()

    # -- drag -------------------------------------------------------------
    def _start_drag(self, event):
        self._drag = {"x": event.x_root - self.top.winfo_x(),
                      "y": event.y_root - self.top.winfo_y()}

    def _drag_move(self, event):
        x = event.x_root - self._drag["x"]
        y = event.y_root - self._drag["y"]
        self.top.geometry(f"+{max(0, x)}+{max(0, y)}")

    # -- actions ----------------------------------------------------------
    def _on_run(self):
        goal = self.entry.get().strip()
        if not goal:
            return
        if self.controller.start(goal):
            self.entry.delete(0, "end")
        self._render()

    def _on_talk(self):
        self.status.config(text="listening…")

        def worker():
            text = self.controller.push_to_talk()
            self.top.after(0, lambda: self._talk_done(text))

        threading.Thread(target=worker, daemon=True).start()

    def _talk_done(self, text: str):
        if text:
            self.entry.delete(0, "end")
            self.entry.insert(0, text)
            self._last_say = f"heard: {text}"
            # talking runs the goal, Skydive-style: speak -> it goes
            if not self.controller.state.running:
                self.controller.start(text)
                self.entry.delete(0, "end")
        else:
            self._last_say = "no speech heard"
        self._render()

    def _on_stop(self):
        self.controller.stop()
        self._last_say = "stopped"
        self._render()

    def _on_escape(self, _event=None):
        now = time.monotonic()
        if now - self._esc_at < 0.7:      # Esc-Esc = stop, like Skydive
            self._on_stop()
            self._esc_at = 0.0
        else:
            self._esc_at = now

    def _open_app(self):
        try:
            exe = sys.executable
            subprocess.Popen([exe, "-m", "opendive.cli", "app"], start_new_session=True,
                             stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        except Exception:
            pass

    # -- render/poll --------------------------------------------------------
    def _render(self):
        st = self.controller.state
        self.dot.itemconfig(self._dot_id, fill=status_color(st))
        if st.running:
            label = "working…"
        elif st.last_status in ("done", "error") or st.last_message:
            label = st.last_status
        else:
            label = "ready"
        say = (self._last_say or "").strip()
        text = say[:44] if say else f"OpenDive · {label}"
        self.status.config(text=text)
        self._last_say = say

    def _poll(self):
        if not self._polling:
            return
        for event, kw in self.controller.drain_events():
            if event == "say":
                self._last_say = (kw.get("text") or "")[:80]
            elif event == "action":
                a = kw.get("action", {})
                if a.get("x") is not None and a.get("y") is not None:
                    sw, sh = self.top.winfo_screenwidth(), self.top.winfo_screenheight()
                    self._halo.show(a["x"], a["y"], sw, sh)
            elif event == "approval_requested":
                self._ask_approval(kw)
            elif event == "voice_transcript":
                self.entry.delete(0, "end")
                self.entry.insert(0, kw.get("text", ""))
            elif event == "finished":
                self._last_say = (kw.get("message") or "")[:80]
        self._render()
        if self._polling:
            try:
                self.top.after(120, self._poll)
            except Exception:  # window already destroyed
                self._polling = False

    def _ask_approval(self, kw):
        from tkinter import messagebox

        desc = "; ".join(a.get("kind", "?") + (f" {a['text']!r}" if a.get("text") else "")
                         for a in kw.get("actions", []))
        ok = messagebox.askyesno("OpenDive — approval needed",
                                 f"{kw.get('level', '?')} action:\n{desc}\n\nAllow it?",
                                 parent=self.top)
        self.controller.answer_approval(ok)

    def close(self):
        self._polling = False
        try:
            self.top.destroy()
        except Exception:
            pass


def run_dock(x: int | None = None, y: int | None = None, provider: str = "",
             model: str = "", desktop: str = "") -> int:
    ok, why = _tk_available()
    if not ok:
        print("OpenDive dock needs a display.")
        print(f"  {why}")
        print("  On a server: xvfb-run -a opendive dock   (or use: opendive run …)")
        return 2
    import tkinter as tk

    root = tk.Tk()
    root.withdraw()
    controller = AppController()
    if provider:
        controller.set_provider(provider)
    if model:
        controller.set_model(model)
    if desktop:
        controller.set_desktop(desktop)
    bar = SessionBar(controller, x=x, y=y)
    bar.top.protocol("WM_DELETE_WINDOW", lambda: (bar.close(), root.destroy()))
    root.mainloop()
    return 0
