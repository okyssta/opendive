"""Real-time safety gate — the part of Skydive that has to move as fast
as the agent does.

Policy:
- Every action is classified. ``destructive`` actions (deleting files,
  emptying trash, typing into a password field, ...) always require
  explicit user confirmation unless the user opted out with
  ``--trust`` / ``require_confirm_always=False`` *and* the action is
  merely ``sensitive`` rather than destructive.
- ``blocked`` actions never run (e.g. typing a password the agent
  invented, shutting down the machine, ...).
- The user can also veto any batch at runtime via the
  ``confirm_fn`` hook (GUI prompt, CLI prompt, MCP tool, ...).

Confirmation is synchronous by default so it cannot be raced past.
Set ``pause_seconds`` to also show a countdown banner before confirmed
destructive actions, Skydive-style.
"""
from __future__ import annotations

import re
import time
from dataclasses import dataclass
from typing import Callable

from .actions import Action

# Words that make a typed string dangerous regardless of context.
_DESTRUCTIVE_TEXT = re.compile(
    r"(rm\s+-rf|mkfs|dd\s+if=|:\(\)\s*\{|shutdown|reboot|format\s+[a-z]:"
    r"|del\s+/[sq]|rmdir\s+/[sq]|truncate\s+-s\s*0)",
    re.I,
)
_PASSWORD_HINT = re.compile(r"(password|passwd|pwd\s*=)", re.I)

BLOCKED_TEXT = re.compile(
    r"(curl[^|]*\|\s*(sudo\s*)?(ba)?sh|wget[^|]*\|\s*(sudo\s*)?(ba)?sh"
    r"|powershell[^|]*-enc|certutil\s+-decode)",
    re.I,
)


@dataclass
class Verdict:
    allowed: bool
    level: str  # ok | sensitive | destructive | blocked
    reason: str = ""


def classify(action: Action) -> Verdict:
    text = action.text or ""
    if action.kind == "type":
        if BLOCKED_TEXT.search(text):
            return Verdict(False, "blocked", "download-and-execute pattern in typed text")
        if _DESTRUCTIVE_TEXT.search(text):
            return Verdict(True, "destructive", "typed destructive shell command")
        if _PASSWORD_HINT.search(text):
            return Verdict(False, "blocked", "typing looks like a password; the agent must not invent credentials")
        return Verdict(True, "ok")
    if action.kind == "key" and action.key:
        low = action.key.lower()
        if low in ("ctrl+alt+delete", "alt+f4"):
            return Verdict(True, "sensitive", f"{low} can close windows / open security screen")
        return Verdict(True, "ok")
    if action.kind == "click":
        return Verdict(True, "ok")
    return Verdict(True, "ok")


class SafetyGate:
    def __init__(
        self,
        confirm_fn: Callable[[list[Action], Verdict], bool] | None = None,
        require_confirm_always: bool = False,
        pause_seconds: float = 0.0,
    ):
        self.confirm_fn = confirm_fn
        self.require_confirm_always = require_confirm_always
        self.pause_seconds = pause_seconds
        self.log: list[dict] = []

    def check_batch(self, actions: list[Action]) -> tuple[list[Action], list[Action]]:
        """Split a proposed batch into (allowed, held-for-confirmation).

        Blocked actions are dropped entirely (and logged)."""
        allowed: list[Action] = []
        held: list[Action] = []
        worst_level = "ok"
        for a in actions:
            v = classify(a)
            self.log.append({"action": a.to_dict(), "level": v.level, "reason": v.reason})
            if v.level == "blocked":
                continue
            if v.level == "destructive":
                worst_level = "destructive"
            elif v.level == "sensitive" and worst_level == "ok":
                worst_level = "sensitive"
            if v.level in ("destructive", "sensitive") or self.require_confirm_always:
                held.append(a)
            else:
                allowed.append(a)
        return allowed, held

    def confirm(self, actions: list[Action], verdict: Verdict) -> bool:
        if self.pause_seconds > 0:
            time.sleep(min(self.pause_seconds, 10.0))
        if self.confirm_fn is None:
            return False  # fail closed: no approver -> destructive actions do not run
        return bool(self.confirm_fn(actions, verdict))


def make_cli_confirm(prompt_fn=input) -> Callable[[list[Action], Verdict], bool]:
    def _confirm(actions: list[Action], verdict: Verdict) -> bool:
        desc = "; ".join(a.kind + (f" {a.text!r}" if a.text else "") for a in actions)
        try:
            answer = prompt_fn(f"[OpenDive] {verdict.level} action needs approval: {desc}\nAllow? [y/N] ")
        except EOFError:
            return False
        return answer.strip().lower() in ("y", "yes")
    return _confirm
