"""SVG normalisation and rendering (resvg fast path, Chromium fallback)."""
from __future__ import annotations

import re
import time
from typing import Any

from .browser import render_document
from .config import clamp_int

_SVG_RE = re.compile(r"<svg\b.*?</svg\s*>", re.IGNORECASE | re.DOTALL)
_OPEN_TAG_RE = re.compile(r"<svg\b[^>]*>", re.IGNORECASE | re.DOTALL)
_VIEWBOX_RE = re.compile(
    r"viewBox\s*=\s*[\"']\s*([-+]?[\d.]+)[\s,]+([-+]?[\d.]+)[\s,]+([\d.]+)[\s,]+([\d.]+)\s*[\"']",
    re.IGNORECASE,
)


def extract_svg(text: str) -> str:
    """Pull an <svg> element out of text/code fences and strip XML prolog."""
    if not text or not text.strip():
        raise ValueError("svg is empty")
    cleaned = text.strip()
    cleaned = re.sub(r"^```[a-zA-Z]*\s*", "", cleaned)
    cleaned = re.sub(r"\s*```$", "", cleaned)
    m = _SVG_RE.search(cleaned)
    if not m:
        raise ValueError("No <svg>...</svg> element found in the provided string.")
    svg = m.group(0).strip()
    svg = re.sub(r"<\?xml[^>]*\?>", "", svg).strip()
    svg = re.sub(r"<!DOCTYPE[^>]*>", "", svg, flags=re.IGNORECASE).strip()
    return svg


def _attr_number(open_tag: str, name: str) -> float | None:
    m = re.search(rf"\b{name}\s*=\s*[\"']\s*([\d.]+)\s*(?:px)?\s*[\"']", open_tag, re.IGNORECASE)
    if not m:
        return None
    try:
        v = float(m.group(1))
        return v if v > 0 else None
    except ValueError:
        return None


def normalize_svg(svg: str, width: int | None, height: int | None) -> tuple[str, int, int, float | None]:
    """Return (svg_with_viewbox, logical_width, logical_height, aspect)."""
    svg = extract_svg(svg)
    open_m = _OPEN_TAG_RE.search(svg)
    if not open_m:
        raise ValueError("Invalid SVG: missing opening <svg> tag.")
    open_tag = open_m.group(0)
    vb_m = _VIEWBOX_RE.search(open_tag)
    vb_w = vb_h = None
    if vb_m:
        vb_w, vb_h = float(vb_m.group(3)), float(vb_m.group(4))
    svg_w = _attr_number(open_tag, "width")
    svg_h = _attr_number(open_tag, "height")

    if not vb_m:
        if svg_w and svg_h:
            vb_w, vb_h = svg_w, svg_h
        elif width and height:
            vb_w, vb_h = float(width), float(height)
        else:
            vb_w, vb_h = 1024.0, 1024.0
        new_open = open_tag[:-1] + f' viewBox="0 0 {vb_w:g} {vb_h:g}">'
        svg = svg[: open_m.start()] + new_open + svg[open_m.end():]
    if not vb_w or not vb_h or vb_w <= 0 or vb_h <= 0:
        vb_w, vb_h = 1024.0, 1024.0

    aspect = vb_w / vb_h
    if width is None and height is None:
        # Fit the viewBox into a 1024px longest side by default.
        longest = max(vb_w, vb_h)
        factor = 1024.0 / longest if longest else 1.0
        lw = max(1, round(vb_w * factor))
        lh = max(1, round(vb_h * factor))
    elif height is None:
        lw = int(width)
        lh = max(1, round(lw / aspect))
    elif width is None:
        lh = int(height)
        lw = max(1, round(lh * aspect))
    else:
        lw, lh = int(width), int(height)

    lw = clamp_int(lw, 1024, 16, 2048)
    lh = clamp_int(lh, 1024, 16, 2048)
    return svg, lw, lh, aspect


def _can_use_resvg(svg: str) -> bool:
    lower = svg.lower()
    for token in ("<text", "<tspan", "<foreignobject", "<style", "<image", "<script", "@font-face", "<filter"):
        if token in lower:
            return False
    return True


def _render_resvg(svg: str, out_w: int, out_h: int, background: str | None) -> bytes | None:
    try:
        import resvg_py  # type: ignore
    except Exception:
        return None
    try:
        result = resvg_py.svg_to_bytes(
            svg_string=svg,
            width=int(out_w),
            height=int(out_h),
            background=background,
        )
        data = bytes(result)
        if data[:8] != b"\x89PNG\r\n\x1a\n":
            return None
        return data
    except Exception:
        return None


async def render_svg(
    svg: str,
    *,
    width: int | None = None,
    height: int | None = None,
    background: str = "transparent",
    scale: int = 2,
    diagnostics: bool = True,
) -> tuple[bytes, dict[str, Any]]:
    started = time.perf_counter()
    svg_norm, lw, lh, aspect = normalize_svg(svg, width, height)
    scale = clamp_int(scale, 2, 1, 3)
    if lw * scale > 4096:
        scale = max(1, 4096 // lw)
    if lh * scale > 4096:
        scale = max(1, 4096 // lh)
    transparent = background.strip().lower() in ("transparent", "none", "")
    out_w, out_h = lw * scale, lh * scale

    meta_base: dict[str, Any] = {
        "logical_width": lw,
        "logical_height": lh,
        "scale": scale,
    }

    if transparent:
        bg_css = "transparent"
        bg_resvg = None
    else:
        bg_css = background
        bg_resvg = background

    # Same aspect as the viewBox and shapes-only -> fast resvg path.
    canvas_aspect = lw / lh
    aspect_ok = abs(canvas_aspect - aspect) / aspect < 0.01
    if aspect_ok and _can_use_resvg(svg_norm):
        png = _render_resvg(svg_norm, out_w, out_h, bg_resvg)
        if png is not None:
            meta = {
                **meta_base,
                "engine": "resvg",
                "render_ms": round((time.perf_counter() - started) * 1000),
                "warnings": [],
            }
            return png, meta

    wrapper = f"""<!doctype html>
<html><head><meta charset="utf-8"><style>
html,body{{margin:0;padding:0;width:100%;height:100%;background:{bg_css};}}
svg{{display:block;width:100vw;height:100vh;}}
</style></head><body>{svg_norm}</body></html>"""
    png, meta = await render_document(
        wrapper,
        width=lw,
        height=lh,
        scale=scale,
        background="transparent" if transparent else background,
        transparent=transparent,
        diagnostics=diagnostics,
        omit_request_warnings=True,
    )
    meta.update(meta_base)
    meta["engine"] = "chromium"
    meta["render_ms"] = round((time.perf_counter() - started) * 1000)
    return png, meta
