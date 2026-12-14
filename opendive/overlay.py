"""On-screen overlay: shows what the agent is doing, live.

Skydive draws annotations and narration over the desktop. OpenDive's
overlay is deliberately tiny and dependency-free: it renders narration
and the pending action onto frames for *observation* (used by the demo
and for recorded runs), and — on a real desktop — can show a floating
status window via Tk (stdlib).

The core value is the API: anything that can draw (web overlay, portal,
Wayland layer-shell, ...) can consume the same events.
"""
from __future__ import annotations

from PIL import Image, ImageDraw, ImageFont

from .actions import Action


def _font(size: int = 18):
    try:
        return ImageFont.load_default(size=size)
    except TypeError:
        return ImageFont.load_default()


def annotate(frame: Image.Image, say: str | None = None, action: Action | None = None,
             banner: str | None = None) -> Image.Image:
    """Return a copy of ``frame`` with OpenDive's overlay drawn on it."""
    img = frame.copy().convert("RGB")
    d = ImageDraw.Draw(img, "RGBA")
    w, h = img.size
    f = _font(18)

    # top-left status chip
    chip = "OpenDive"
    tw = d.textlength(chip, font=f)
    d.rounded_rectangle([12, 12, 12 + tw + 24, 46], radius=10, fill=(10, 12, 18, 200))
    d.ellipse([22, 24, 34, 36], fill=(90, 220, 140, 255))
    d.text((42, 20), chip, fill=(240, 244, 255, 255), font=f)

    # action marker (normalized coords -> pixels)
    if action is not None and action.x is not None and action.y is not None:
        px, py_px = action.x / 1000.0 * w, action.y / 1000.0 * h
        r = 16
        color = (255, 90, 90, 255) if "del" in (action.kind or "") else (90, 200, 255, 255)
        d.ellipse([px - r, py_px - r, px + r, py_px + r], outline=color, width=3)
        d.ellipse([px - 3, py_px - 3, px + 3, py_px + 3], fill=color)

    # narration bar
    text = banner or say
    if text:
        pad = 12
        tw = d.textlength(text, font=f)
        bw = min(int(tw) + pad * 2, w - 24)
        y0 = h - 58
        d.rounded_rectangle([12, y0, 12 + bw, y0 + 42], radius=10, fill=(10, 12, 18, 215))
        d.text((12 + pad, y0 + 11), text[:120], fill=(240, 244, 255, 255), font=f)
    return img


class TkOverlay:
    """Floating status window (Tkinter, stdlib). Optional; only used
    when explicitly started. On headless boxes this is a no-op.

    For the full windowed app use `opendive app` (opendive.app.TkApp);
    this class remains for embedding a status chip in other tools.
    """

    def __init__(self):
        self._root = None
        self._label = None

    def start(self):
        try:
            import tkinter as tk
        except Exception:
            return False
        try:
            self._root = tk.Tk()
        except Exception:
            return False
        self._root.title("OpenDive")
        self._root.attributes("-topmost", True)
        self._label = tk.Label(self._root, text="OpenDive ready", bg="#0a0c12", fg="#f0f4ff",
                               font=("Helvetica", 12), padx=14, pady=10)
        self._label.pack()
        return True

    def say(self, text: str):
        if self._label is not None:
            self._label.config(text=f"OpenDive: {text[:80]}")

    def stop(self):
        if self._root is not None:
            try:
                self._root.destroy()
            except Exception:
                pass
            self._root = None
