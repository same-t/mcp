"""Saving rendered bytes, optional format conversion and MCP result building."""
from __future__ import annotations

import base64
import io
import json
import secrets
import time
from pathlib import Path
from typing import Any

from mcp.server.fastmcp import Image

from .config import EXT_BY_FORMAT, MIME_BY_FORMAT, normalize_format, output_dir

try:  # Pillow is a hard dependency, but keep imports defensive for clearer errors.
    from PIL import Image as PILImage
except Exception:  # pragma: no cover
    PILImage = None


def resolve_output_path(output_path: str | None, prefix: str, ext: str) -> Path:
    if output_path:
        p = Path(output_path).expanduser()
        if not p.is_absolute():
            p = Path.cwd() / p
        if p.exists() and p.is_dir():
            p = p / f"{prefix}-{time.strftime('%Y%m%d-%H%M%S')}-{secrets.token_hex(2)}.{ext}"
        elif not p.suffix:
            p = p.with_suffix(f".{ext}")
        p.parent.mkdir(parents=True, exist_ok=True)
        return p.resolve()
    out = output_dir()
    stamp = time.strftime("%Y%m%d-%H%M%S")
    return (out / f"{prefix}-{stamp}-{secrets.token_hex(2)}.{ext}").resolve()


def encode_bytes(data: bytes, fmt: str) -> bytes:
    """Convert PNG bytes to the requested output format."""
    fmt = normalize_format(fmt)
    if fmt == "png":
        return data
    if PILImage is None:  # pragma: no cover
        raise RuntimeError("Pillow is required for format conversion")
    img = PILImage.open(io.BytesIO(data))
    buf = io.BytesIO()
    if fmt == "webp":
        img.save(buf, format="WEBP", quality=92, method=4)
    elif fmt == "jpeg":
        if img.mode in ("RGBA", "LA", "P"):
            img = img.convert("RGBA")
            bg = PILImage.new("RGB", img.size, (255, 255, 255))
            bg.paste(img, mask=img.split()[-1])
            img = bg
        elif img.mode != "RGB":
            img = img.convert("RGB")
        img.save(buf, format="JPEG", quality=92, optimize=True)
    return buf.getvalue()


def image_size(data: bytes) -> tuple[int, int] | None:
    if PILImage is None:  # pragma: no cover
        return None
    try:
        with PILImage.open(io.BytesIO(data)) as img:
            return img.size
    except Exception:
        return None


def build_image_result(
    png_bytes: bytes,
    meta: dict[str, Any],
    *,
    prefix: str,
    output_path: str | None = None,
    fmt: str = "png",
) -> list[Any]:
    """Convert the render, write it to disk and build [Image, text] MCP content."""
    fmt = normalize_format(fmt)
    ext = EXT_BY_FORMAT[fmt]
    data = encode_bytes(png_bytes, fmt)
    path = resolve_output_path(output_path, prefix, ext)
    path.write_bytes(data)

    size = image_size(data)
    if size:
        meta["width"], meta["height"] = size
    meta["path"] = str(path)
    meta["format"] = fmt
    meta["bytes"] = len(data)

    text = json.dumps(meta, ensure_ascii=False, indent=2)
    return [Image(data=data, format=fmt), text]


def build_video_result(poster_png: bytes, meta: dict[str, Any]) -> list[Any]:
    """Return a poster frame as image content plus metadata pointing at the video.

    In the report: `path` and `poster_path` point at the poster PNG (the returned image),
    `video_path` points at the encoded animation file.
    """
    poster_meta = dict(meta)
    poster_meta["video_path"] = meta.get("video_path") or meta.get("path")
    poster_meta["path"] = str(meta.get("poster_path"))
    poster_meta["poster"] = True
    poster_meta["poster_format"] = "png"
    data = encode_bytes(poster_png, "png")
    text = json.dumps(poster_meta, ensure_ascii=False, indent=2)
    return [Image(data=data, format="png"), text]
