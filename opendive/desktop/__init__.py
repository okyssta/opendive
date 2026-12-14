"""Desktop backends: everything the agent needs to see and touch a screen.

Two implementations ship in the box:
- FakeDesktop: a deterministic synthetic desktop (no display needed).
  Perfect for tests, CI, demos, and developing providers.
- PyAutoGuiDesktop: the real desktop via pyautogui (optional dependency).

Any third party can implement the same small interface.
"""
from __future__ import annotations

import io
import time
from typing import Protocol

from PIL import Image, ImageDraw, ImageFont

from ..actions import Action


class Desktop(Protocol):
    name: str

    def size(self) -> tuple[int, int]:
        """(width, height) in pixels."""
        ...

    def screenshot(self) -> Image.Image:
        """Current frame as a PIL image."""
        ...

    def stream(self, fps: float = 4.0):
        """Yield frames continuously — the Skydive-style live feed."""
        ...

    def execute(self, action: Action) -> None:
        ...

    def close(self) -> None:
        ...


def _denorm(x: float, width: int) -> int:
    return max(0, min(width - 1, int(x / 1000.0 * width)))


def _font(size: int = 16):
    try:
        return ImageFont.load_default(size=size)  # Pillow >= 10.1
    except TypeError:
        return ImageFont.load_default()


class _Element:
    __slots__ = ("label", "x", "y", "w", "h", "kind", "text")

    def __init__(self, label, x, y, w, h, kind="button", text=""):
        self.label, self.x, self.y, self.w, self.h = label, x, y, w, h
        self.kind, self.text = kind, text

    def contains(self, px, py):
        return self.x <= px < self.x + self.w and self.y <= py < self.y + self.h


class FakeDesktop:
    """A tiny synthetic desktop: a window with a text field and buttons.

    Clicking the "Notepad" button focuses the text field; typing appends
    text; "Save" turns the text green and sets ``saved``. A click counter
    is rendered into the frame so perception loops can observe effects.
    """

    name = "fake"

    def __init__(self, width: int = 1024, height: int = 640):
        self.width, self.height = width, height
        self.elements: list[_Element] = [
            _Element("notepad", 60, 60, 560, 420, kind="window"),
            _Element("text-field", 90, 120, 500, 200, kind="field"),
            _Element("btn-open", 90, 350, 150, 44, kind="button"),
            _Element("btn-save", 260, 350, 150, 44, kind="button"),
            _Element("btn-clear", 430, 350, 150, 44, kind="button"),
        ]
        self.focused: str | None = None
        self.text: str = ""
        self.saved_text: str | None = None
        self.clicks = 0
        self.keys_pressed: list[str] = []
        self.cursor = (300, 300)
        self._closed = False

    # -- perception -----------------------------------------------------
    def size(self):
        return self.width, self.height

    def screenshot(self) -> Image.Image:
        img = Image.new("RGB", (self.width, self.height), (24, 26, 32))
        d = ImageDraw.Draw(img)
        f, big = _font(16), _font(26)
        # window chrome
        d.rounded_rectangle([60, 60, 620, 480], radius=10, fill=(38, 41, 52), outline=(80, 86, 105), width=2)
        d.rectangle([60, 60, 620, 100], fill=(52, 56, 72))
        d.text((76, 70), "Notepad — OpenDive demo", fill=(230, 233, 240), font=f)
        d.text((640, 70), f"clicks: {self.clicks}", fill=(160, 200, 255), font=f)
        # text field
        focused = self.focused == "text-field"
        d.rounded_rectangle([90, 120, 590, 320], radius=6,
                            fill=(20, 22, 28), outline=(90, 200, 255) if focused else (70, 76, 92), width=3 if focused else 2)
        d.text((104, 138), "Type here…", fill=(120, 128, 145), font=f)
        if self.text:
            d.text((104, 170), self.text[:60], fill=(235, 238, 245), font=big)
        if self.saved_text is not None:
            d.text((104, 290), "✓ SAVED", fill=(110, 255, 160), font=f)
        # buttons
        for label, (bx, by, bw), bg in [
            ("Open", (90, 350, 150), (64, 110, 220)),
            ("Save", (260, 350, 150), (46, 160, 90)),
            ("Clear", (430, 350, 150), (170, 70, 70)),
        ]:
            d.rounded_rectangle([bx, by, bx + bw, by + 44], radius=8, fill=bg)
            tw = d.textlength(label, font=f)
            d.text((bx + (bw - tw) / 2, by + 13), label, fill=(255, 255, 255), font=f)
        # cursor
        cx, cy = self.cursor
        d.polygon([(cx, cy), (cx + 14, cy + 20), (cx + 4, cy + 20), (cx + 8, cy + 28)], fill=(255, 255, 255), outline=(0, 0, 0))
        return img

    def stream(self, fps: float = 4.0):
        interval = 1.0 / max(fps, 0.1)
        while not self._closed:
            t0 = time.monotonic()
            yield self.screenshot()
            dt = time.monotonic() - t0
            if dt < interval:
                time.sleep(interval - dt)

    # -- actuation ------------------------------------------------------
    def execute(self, action: Action) -> None:
        w, h = self.width, self.height
        kind = action.kind
        if kind in ("click", "double_click"):
            if action.x is None or action.y is None:
                return
            px, py = _denorm(action.x, w), _denorm(action.y, h)
            self.cursor = (px, py)
            self.clicks += 1
            hit = next((e for e in self.elements if e.contains(px, py) and e.kind != "window"), None)
            if hit is not None:
                if hit.label == "text-field":
                    self.focused = "text-field"
                elif hit.label == "btn-save":
                    self.saved_text = self.text
                elif hit.label == "btn-clear":
                    self.text, self.saved_text = "", None
                    self.focused = "text-field"
                elif hit.label == "btn-open":
                    self.focused = "text-field"
        elif kind == "move":
            if action.x is not None and action.y is not None:
                self.cursor = (_denorm(action.x, w), _denorm(action.y, h))
        elif kind == "drag":
            if None not in (action.x, action.y):
                self.cursor = (_denorm(action.x, w), _denorm(action.y, h))
            if None not in (action.x2, action.y2):
                self.cursor = (_denorm(action.x2, w), _denorm(action.y2, h))
        elif kind == "type":
            if self.focused == "text-field" and action.text:
                self.text += action.text
        elif kind == "key":
            if action.key:
                self.keys_pressed.append(action.key)
                if action.key.lower() == "ctrl+s" and self.focused == "text-field":
                    self.saved_text = self.text
        elif kind == "scroll":
            if action.x is not None and action.y is not None:
                self.cursor = (_denorm(action.x, w), _denorm(action.y, h))
        elif kind == "wait":
            time.sleep(min(max(action.ms or 0, 0), 10_000) / 1000.0)

    def close(self) -> None:
        self._closed = True


class PyAutoGuiDesktop:
    """The real desktop. Requires the optional `pyautogui` dependency
    and a display (X11/Wayland on Linux, Aqua on macOS, Win32 on Windows).
    """

    name = "pyautogui"

    def __init__(self, duration: float = 0.05):
        import pyautogui  # optional dependency, imported lazily

        self._pag = pyautogui
        pyautogui.FAILSAFE = True  # slam a corner to abort
        self._duration = duration

    def size(self):
        return self._pag.size()

    def screenshot(self) -> Image.Image:
        return self._pag.screenshot()

    def stream(self, fps: float = 4.0):
        interval = 1.0 / max(fps, 0.1)
        while True:
            t0 = time.monotonic()
            yield self.screenshot()
            dt = time.monotonic() - t0
            if dt < interval:
                time.sleep(interval - dt)

    def execute(self, action: Action) -> None:
        pag = self._pag
        w, h = self.size()
        kind = action.kind
        if kind == "click":
            pag.click(_denorm(action.x, w), _denorm(action.y, h), duration=self._duration)
        elif kind == "double_click":
            pag.doubleClick(_denorm(action.x, w), _denorm(action.y, h), duration=self._duration)
        elif kind == "move":
            pag.moveTo(_denorm(action.x, w), _denorm(action.y, h), duration=self._duration)
        elif kind == "drag":
            pag.moveTo(_denorm(action.x, w), _denorm(action.y, h), duration=self._duration)
            pag.dragTo(_denorm(action.x2, w), _denorm(action.y2, h), duration=self._duration)
        elif kind == "type":
            if action.text:
                pag.write(action.text, interval=0.01)
        elif kind == "key":
            if action.key:
                pag.hotkey(*action.key.lower().split("+")) if "+" in action.key else pag.press(action.key.lower())
        elif kind == "scroll":
            if action.amount:
                pag.scroll(action.amount)
        elif kind == "wait":
            time.sleep(min(max(action.ms or 0, 0), 10_000) / 1000.0)

    def close(self) -> None:
        pass


def load_desktop(name: str = "fake") -> Desktop:
    if name == "fake":
        return FakeDesktop()
    if name == "pyautogui":
        return PyAutoGuiDesktop()
    raise ValueError(f"unknown desktop backend: {name!r} (expected 'fake' or 'pyautogui')")


def frame_to_png_bytes(img: Image.Image) -> bytes:
    buf = io.BytesIO()
    img.save(buf, format="PNG")
    return buf.getvalue()


def frame_to_base64(img: Image.Image) -> str:
    import base64

    return base64.b64encode(frame_to_png_bytes(img)).decode("ascii")
