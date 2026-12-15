"""Configuration, paths and small shared helpers for image-mcp."""
from __future__ import annotations

import os
from pathlib import Path

PACKAGE_DIR = Path(__file__).resolve().parent
ASSETS_DIR = PACKAGE_DIR / "assets"
FONTS_DIR = ASSETS_DIR / "fonts"
THREE_DIR = ASSETS_DIR / "three"
ECHARTS_DIR = ASSETS_DIR / "echarts"
RECIPES_DIR = ASSETS_DIR / "recipes"
DESIGN_GUIDE_PATH = ASSETS_DIR / "design_guide.md"
FONTS_CSS_PATH = ASSETS_DIR / "fonts.css"

# Fake, fully local origin used to serve user HTML + bundled assets to Chromium.
ORIGIN = "https://image-mcp.local"
PAGE_URL = f"{ORIGIN}/__page__.html"
ASSET_PREFIX = "/__assets__/"

MIME_BY_FORMAT = {
    "png": "image/png",
    "webp": "image/webp",
    "jpeg": "image/jpeg",
    "jpg": "image/jpeg",
}

EXT_BY_FORMAT = {"png": "png", "webp": "webp", "jpeg": "jpg", "jpg": "jpg"}


def output_dir() -> Path:
    """Directory where renders are stored when no explicit output_path is given."""
    raw = os.environ.get("IMAGE_MCP_OUTPUT_DIR", "~/.image-mcp/outputs")
    path = Path(raw).expanduser()
    path.mkdir(parents=True, exist_ok=True)
    return path


def clamp_int(value, default: int, lo: int, hi: int) -> int:
    try:
        n = int(value)
    except (TypeError, ValueError):
        return default
    return max(lo, min(hi, n))


def clamp_float(value, default: float, lo: float, hi: float) -> float:
    try:
        n = float(value)
    except (TypeError, ValueError):
        return default
    return max(lo, min(hi, n))


def normalize_format(fmt: str | None) -> str:
    f = (fmt or "png").strip().lower()
    if f == "jpg":
        f = "jpeg"
    if f not in ("png", "webp", "jpeg"):
        raise ValueError(f"Unsupported format {fmt!r}. Use 'png', 'webp' or 'jpeg'.")
    return f
