"""OpenDive app icon — generated with Pillow, shipped as PNGs in assets/.

One design, six sizes: a dark rounded tile with a cyan dive-arrow
(down-right) breaking out of a ring. Legible at 16 px, crisp at 512.

    from opendive.icon import icon_path, make_icon
    icon_path(64)       # .../opendive/assets/icon-64.png
    make_icon(128)      # PIL.Image
"""
from __future__ import annotations

from pathlib import Path

ASSETS = Path(__file__).resolve().parent / "assets"
SIZES = (16, 24, 32, 48, 64, 128, 256, 512)

BG = (16, 19, 28)          # near-black navy
BG2 = (26, 32, 48)         # tile highlight
CYAN = (86, 200, 255)
CYAN_DIM = (40, 120, 170)
WHITE = (240, 245, 255)


def make_icon(size: int = 256):
    """Render the icon at `size` px (supersampled 4x for clean edges)."""
    from PIL import Image, ImageDraw

    s = max(size, 8) * 4
    img = Image.new("RGBA", (s, s), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)

    # rounded tile with a subtle top-light gradient
    r = int(s * 0.22)
    d.rounded_rectangle([0, 0, s - 1, s - 1], radius=r, fill=BG)
    d.rounded_rectangle([int(s * 0.03), int(s * 0.03), s - int(s * 0.03), int(s * 0.46)],
                        radius=int(r * 0.8), fill=BG2)
    d.rounded_rectangle([0, 0, s - 1, s - 1], radius=r, outline=(48, 58, 84), width=max(2, s // 90))

    # ring (the "portal") — open at the lower-right where the arrow dives
    cx = cy = s * 0.46
    rad = s * 0.27
    ring_w = max(4, int(s * 0.065))
    d.arc([cx - rad, cy - rad, cx + rad, cy + rad], start=58, end=400,
          fill=CYAN, width=ring_w)

    # dive arrow: shaft from upper-left inside the ring to lower-right,
    # with a solid head pointing down-right
    shaft_w = max(5, int(s * 0.085))
    x1, y1 = s * 0.36, s * 0.36
    x2, y2 = s * 0.70, s * 0.70
    d.line([x1, y1, x2, y2], fill=WHITE, width=shaft_w)
    head = s * 0.16
    d.polygon([
        (x2 + head * 0.55, y2 + head * 0.55),
        (x2 - head * 0.55, y2 + head * 0.05),
        (x2 + head * 0.05, y2 - head * 0.55),
    ], fill=WHITE)

    # small accent dot top-right inside the ring gap
    dr = s * 0.035
    d.ellipse([s * 0.68 - dr, s * 0.24 - dr, s * 0.68 + dr, s * 0.24 + dr], fill=CYAN)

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
