"""Frame preparation for provider calls.

Small local VLMs are dramatically faster on downscaled, JPEG-compressed
frames. `prepare_frame` shrinks a frame to `max_side` pixels and encodes
it as JPEG — the agent loop calls it once per model step, so every
provider (hosted or local) sends the same compact representation.

Returns (base64_png_or_jpeg, mime) — most local OpenAI-compatible servers
and Ollama accept JPEG data URIs; hosted providers accept both. We default
to JPEG for speed, PNG when the caller asks for lossless.
"""
from __future__ import annotations

import base64
import io

from PIL import Image


def prepare_frame(img: Image.Image, max_side: int = 1280, fmt: str = "JPEG", quality: int = 82) -> tuple[str, str]:
    """Downscale + encode. Returns (base64_str, mime_type)."""
    w, h = img.size
    scale = min(1.0, max_side / max(w, h)) if max(w, h) > 0 else 1.0
    if scale < 1.0:
        img = img.resize((max(1, int(w * scale)), max(1, int(h * scale))), Image.LANCZOS)
    if fmt.upper() == "PNG":
        buf = io.BytesIO()
        img.save(buf, format="PNG")
        return base64.b64encode(buf.getvalue()).decode("ascii"), "image/png"
    rgb = img.convert("RGB")
    buf = io.BytesIO()
    rgb.save(buf, format="JPEG", quality=quality, optimize=True)
    return base64.b64encode(buf.getvalue()).decode("ascii"), "image/jpeg"
