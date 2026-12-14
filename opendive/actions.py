"""Action schema shared by every provider and desktop backend.

Coordinates are normalized to 0..1000 on both axes (x right, y down),
independent of the actual screen resolution.
"""
from __future__ import annotations

import json
import re
from dataclasses import asdict, dataclass, field


@dataclass
class Action:
    kind: str  # click|double_click|drag|type|key|scroll|move|wait|done|say|needs_user
    x: float | None = None
    y: float | None = None
    x2: float | None = None
    y2: float | None = None
    text: str | None = None
    key: str | None = None
    ms: int | None = None
    amount: int | None = None

    def to_dict(self) -> dict:
        return {k: v for k, v in asdict(self).items() if v is not None}


def _coerce(raw: dict) -> Action:
    kind = str(raw.get("kind") or raw.get("action") or "").strip().lower()
    if not kind:
        raise ValueError(f"action without kind: {raw!r}")
    return Action(
        kind=kind,
        x=_num(raw.get("x")),
        y=_num(raw.get("y")),
        x2=_num(raw.get("x2", raw.get("end_x"))),
        y2=_num(raw.get("y2", raw.get("end_y"))),
        text=raw.get("text"),
        key=raw.get("key") or raw.get("keys"),
        ms=_int(raw.get("ms", raw.get("duration_ms"))),
        amount=_int(raw.get("amount")),
    )


def _num(v):
    if v is None:
        return None
    try:
        return float(v)
    except (TypeError, ValueError):
        return None


def _int(v):
    n = _num(v)
    return int(n) if n is not None else None


@dataclass
class ModelResponse:
    actions: list[Action] = field(default_factory=list)
    say: str | None = None
    done: bool = False
    needs_user: bool = False
    raw: str = ""


def _extract_json_object(text: str) -> dict | None:
    text = text.strip()
    # Strip markdown fences if present.
    fenced = re.search(r"```(?:json)?\s*(.*?)```", text, re.S)
    if fenced:
        text = fenced.group(1).strip()
    try:
        obj = json.loads(text)
        return obj if isinstance(obj, dict) else None
    except json.JSONDecodeError:
        pass
    # Find the first balanced {...} span.
    start = text.find("{")
    if start < 0:
        return None
    depth = 0
    in_str = False
    esc = False
    for i in range(start, len(text)):
        ch = text[i]
        if in_str:
            if esc:
                esc = False
            elif ch == "\\":
                esc = True
            elif ch == '"':
                in_str = False
            continue
        if ch == '"':
            in_str = True
        elif ch == "{":
            depth += 1
        elif ch == "}":
            depth -= 1
            if depth == 0:
                try:
                    obj = json.loads(text[start : i + 1])
                    return obj if isinstance(obj, dict) else None
                except json.JSONDecodeError:
                    return None
    return None


def parse_model_output(text: str) -> ModelResponse:
    """Parse a model's reply into actions.

    Expected shape (any subset):
      {"actions": [{"kind": "click", "x": 500, "y": 500}, ...],
       "say": "optional narration", "done": false, "needs_user": false}

    A bare action object {"kind": ...} is also accepted, as is plain
    text with no JSON (treated as `say`, or `done` if it clearly says so).
    """
    obj = _extract_json_object(text)
    if obj is None:
        low = text.strip().lower()
        if low in ("done", "finished", "complete", "completed"):
            return ModelResponse(done=True, raw=text)
        return ModelResponse(say=text.strip() or None, raw=text)

    actions: list[Action] = []
    raw_actions = obj.get("actions")
    if isinstance(raw_actions, list):
        for item in raw_actions:
            if isinstance(item, dict):
                try:
                    actions.append(_coerce(item))
                except ValueError:
                    continue
    elif obj.get("kind") or obj.get("action"):
        try:
            actions.append(_coerce(obj))
        except ValueError:
            pass

    done = bool(obj.get("done"))
    needs_user = bool(obj.get("needs_user"))
    say = obj.get("say") or obj.get("message") or obj.get("narration")
    if any(a.kind == "done" for a in actions):
        done = True
        actions = [a for a in actions if a.kind != "done"]
    if any(a.kind == "needs_user" for a in actions):
        needs_user = True
        actions = [a for a in actions if a.kind != "needs_user"]
    return ModelResponse(
        actions=actions,
        say=str(say) if say else None,
        done=done,
        needs_user=needs_user,
        raw=text,
    )


SYSTEM_PROMPT = """You are OpenDive, a computer-use agent. You see a live stream of \
screenshots of the user's desktop and you act on it in real time.

Reply with a single JSON object and nothing else:
{"actions": [{"kind": "...", ...}], "say": "short narration or null", \
"done": false, "needs_user": false}

Action kinds (coordinates are 0..1000, origin top-left, x right, y down):
- {"kind": "click", "x": 500, "y": 500}
- {"kind": "double_click", "x": 500, "y": 500}
- {"kind": "move", "x": 500, "y": 500}
- {"kind": "drag", "x": 100, "y": 100, "x2": 800, "y2": 400}
- {"kind": "type", "text": "text to type"}
- {"kind": "key", "key": "enter"}            (e.g. enter, tab, esc, ctrl+s)
- {"kind": "scroll", "x": 500, "y": 500, "amount": -3}   (negative = up)
- {"kind": "wait", "ms": 500}

Batch several independent actions in one reply — do not wait for a new
screenshot between a click and the typing that obviously follows it.
Set "done": true when the goal is fully achieved. Set "needs_user": true
and explain in "say" when a human must decide something (a password, a
choice between options, anything you cannot see). Keep "say" to one short
sentence; it is shown to the user live on an overlay.
Never type passwords or payment details you were not explicitly given."""
