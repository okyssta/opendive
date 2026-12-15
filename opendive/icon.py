"""OpenDive app icon — generated with Pillow, shipped as PNGs in assets/.

Brand mark (matches the README hero): a deep-indigo rounded tile holding
a white crescent ("dive") with a four-point lavender spark — night-sky
quiet. Legible at 16 px, crisp at 512.

    from opendive.icon import icon_path, make_icon
    icon_path(64)       # .../opendive/assets/icon-64.png
    make_icon(128)      # PIL.Image
"""
from __future__ import annotations

import math
from pathlib import Path

ASSETS = Path(__file__).resolve().parent / "assets"
SIZES = (16, 24, 32, 48, 64, 128, 256, 512)

BG = (19, 15, 42)          # deep indigo tile
BG2 = (30, 23, 64)         # tile top highlight
LAV = (196, 164, 255)      # lavender accent
WHITE = (244, 241, 255)    # moon


def make_icon(size: int = 256):
    """Render the icon at `size` px (supersampled 4x for clean edges)."""
    from PIL import Image, ImageDraw

    s = max(size, 8) * 4
    img = Image.new("RGBA", (s, s), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)

    # rounded tile with a soft top light
    r = int(s * 0.22)
    d.rounded_rectangle([0, 0, s - 1, s - 1], radius=r, fill=BG)
    d.rounded_rectangle([int(s * 0.03), int(s * 0.03), s - int(s * 0.03), int(s * 0.46)],
                        radius=int(r * 0.8), fill=BG2)
    d.rounded_rectangle([0, 0, s - 1, s - 1], radius=r, outline=(52, 42, 96), width=max(2, s // 90))

    # crescent: white disc minus an offset tile-coloured disc
    cx, cy, rad = s * 0.46, s * 0.55, s * 0.30
    d.ellipse([cx - rad, cy - rad, cx + rad, cy + rad], fill=WHITE)
    cut_x, cut_y, cut_r = cx + s * 0.13, cy - s * 0.11, rad * 0.86
    d.ellipse([cut_x - cut_r, cut_y - cut_r, cut_x + cut_r, cut_y + cut_r], fill=BG)

    # four-point spark, upper right
    sx, sy, outer, inner = s * 0.73, s * 0.27, s * 0.115, s * 0.035
    pts = []
    for i in range(8):
        ang = -math.pi / 2 + i * math.pi / 4
        rr = outer if i % 2 == 0 else inner
        pts.append((sx + rr * math.cos(ang), sy + rr * math.sin(ang)))
    d.polygon(pts, fill=LAV)

    return img.resize((size, size), Image.LANCZOS)


def write_icons(sizes=SIZES, out_dir: Path | None = None) -> list[Path]:
    out = Path(out_dir) if out_dir else ASSETS
    out.mkdir(parents=True, exist_ok=True)
    paths = []
    for sz in sizes:
        p = out / f"icon-{sz}.png"
        make_icon(sz).save(p)
        paths.append(p)
    return paths


def icon_path(size: int = 256) -> Path | None:
    """Path to a shipped PNG icon, preferring the closest size >= requested."""
    for sz in sorted(SIZES):
        if sz >= size and (ASSETS / f"icon-{sz}.png").exists():
            return ASSETS / f"icon-{sz}.png"
    fallback = ASSETS / "icon-256.png"
    return fallback if fallback.exists() else None


def tk_icon_images(root):
    """Return [PhotoImage…] for root.iconphoto(), or [] when assets/PIL
    are unavailable. Keeps TkApp free of hard asset dependencies."""
    paths = [icon_path(sz) for sz in (64, 32)]
    icons = []
    try:
        from PIL import Image, ImageTk
    except Exception:
        return []
    for p in paths:
        if p and p.exists():
            try:
                icons.append(ImageTk.PhotoImage(Image.open(p)))
            except Exception:
                pass
    return icons


if __name__ == "__main__":
    for p in write_icons():
        print("wrote", p)
