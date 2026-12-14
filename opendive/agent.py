"""The OpenDive agent loop — the Skydive pattern, in the open.

Perception is a *stream*, not a request/response: a background thread
continuously grabs frames and keeps only the latest (dropping frames the
model will never see is what keeps latency near zero). The model thinks
on the newest frame while actions execute; batches of independent
actions run back-to-back without a screenshot in between.

Control invariants:
- The user always wins. Any user input (mouse move / keypress via the
  ``interrupt`` hook, Esc, or a new instruction) aborts the current
  batch immediately.
- Every batch passes the safety gate before a single pixel moves.
- ``needs_user`` pauses the loop and waits for the human instead of
  guessing.
"""
from __future__ import annotations

import threading
import time
from dataclasses import dataclass, field

from .actions import Action, ModelResponse
from .config import Config
from .desktop import Desktop, frame_to_base64
from .frames import prepare_frame
from .providers import Provider
from .safety import SafetyGate


@dataclass
class RunResult:
    status: str  # done | needs_user | interrupted | max_steps | timeout | error
    goal: str
    steps: int = 0
    actions_executed: int = 0
    history: list[dict] = field(default_factory=list)
    message: str = ""
    elapsed: float = 0.0


class FrameStream:
    """Latest-frame-wins frame buffer fed by the desktop's own stream."""

    def __init__(self, desktop: Desktop, fps: float = 4.0):
        self.desktop = desktop
        self.fps = fps
        self._latest = None
        self._seq = 0
        self._lock = threading.Lock()
        self._stop = threading.Event()
        self._thread = threading.Thread(target=self._run, daemon=True, name="opendive-frames")

    def _run(self):
        for frame in self.desktop.stream(fps=self.fps):
            if self._stop.is_set():
                return
            with self._lock:
                self._latest = frame
                self._seq += 1

    def start(self):
        self._thread.start()
        return self

    def latest(self):
        with self._lock:
            return self._latest, self._seq

    def stop(self):
        self._stop.set()


class Agent:
    def __init__(self, desktop: Desktop, provider: Provider, config: Config | None = None,
                 safety: SafetyGate | None = None, on_event=None):
        self.desktop = desktop
        self.provider = provider
        self.config = config or Config()
        self.safety = safety or SafetyGate()
        self.on_event = on_event or (lambda event, **kw: None)
        self._interrupt = threading.Event()

    def interrupt(self):
        """User takes control: abort the current batch immediately."""
        self._interrupt.set()

    def _emit(self, event, **kw):
        try:
            self.on_event(event, **kw)
        except Exception:
            pass

    def run(self, goal: str) -> RunResult:
        cfg = self.config
        started = time.monotonic()
        result = RunResult(status="max_steps", goal=goal)
        stream = FrameStream(self.desktop, fps=cfg.fps).start()
        try:
            # give the stream a first frame
            deadline = time.monotonic() + 5.0
            while stream.latest()[0] is None and time.monotonic() < deadline:
                time.sleep(0.02)

            while result.steps < cfg.max_steps:
                if self._interrupt.is_set():
                    result.status = "interrupted"
                    result.message = "Interrupted by user."
                    break
                if time.monotonic() - started > cfg.max_seconds:
                    result.status = "timeout"
                    result.message = "Time budget exceeded."
                    break

                frame, _seq = stream.latest()
                if frame is None:
                    time.sleep(0.05)
                    continue
                # Downscale+JPEG by default: small local VLMs are several
                # times faster on compact frames; hosted models accept it too.
                frame_b64, _mime = prepare_frame(
                    frame,
                    max_side=getattr(cfg, "frame_max_side", 1280),
                    fmt=getattr(cfg, "frame_format", "JPEG"),
                )
                self._emit("thinking", step=result.steps)
                try:
                    resp: ModelResponse = self.provider.respond(result.history, frame_b64, goal)
                except Exception as e:  # provider/network failure is terminal but clean
                    result.status = "error"
                    result.message = f"{type(e).__name__}: {e}"
                    break

                result.steps += 1
                if resp.say:
                    self._emit("say", text=resp.say)
                    result.history.append({"role": "agent", "text": resp.say,
                                           "actions": [a.to_dict() for a in resp.actions]})

                if resp.needs_user:
                    result.status = "needs_user"
                    result.message = resp.say or "Needs your input."
                    break

                if resp.actions:
                    self._execute_batch(resp.actions, result)
                    if self._interrupt.is_set():
                        result.status = "interrupted"
                        result.message = "Interrupted by user mid-batch."
                        break

                if resp.done:
                    result.status = "done"
                    result.message = resp.say or "Done."
                    break
            else:
                result.status = "max_steps"
                result.message = f"Stopped after {cfg.max_steps} steps."
        finally:
            stream.stop()
            result.elapsed = time.monotonic() - started
        return result

    def _execute_batch(self, actions: list[Action], result: RunResult):
        allowed, held = self.safety.check_batch(actions)
        if held and not self.safety.confirm(held, _verdict_for(held)):
            self._emit("blocked", actions=[a.to_dict() for a in held])
            held = []
        for action in allowed + held:
            if self._interrupt.is_set():
                break
            pacing = 1.0
            if self.config.mouse_speed and self.config.mouse_speed > 0:
                pacing = 1.0 / self.config.mouse_speed
            t0 = time.monotonic()
            self.desktop.execute(action)
            result.actions_executed += 1
            self._emit("action", action=action.to_dict())
            dt = time.monotonic() - t0
            if pacing > 1.0 and action.kind in ("click", "move", "drag"):
                time.sleep(min((pacing - 1.0) * 0.05, 0.5))
            _ = dt


def _verdict_for(actions: list[Action]):
    from .safety import Verdict, classify

    worst = Verdict(True, "ok")
    for a in actions:
        v = classify(a)
        if v.level == "destructive":
            return v
        if v.level == "sensitive" and worst.level == "ok":
            worst = v
    return worst
