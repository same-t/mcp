"""Photorealistic image generation through an OpenAI-compatible API or the free Pollinations backend.

Provider selection (env):
- ``IMAGE_MCP_IMAGE_PROVIDER=openai`` (default): calls ``{IMAGE_MCP_IMAGE_API_BASE}/images/generations``
  with ``IMAGE_MCP_IMAGE_API_KEY`` (or ``OPENAI_API_KEY``).
- ``IMAGE_MCP_IMAGE_PROVIDER=pollinations``: free, no API key. Calls Pollinations' prompt endpoint
  (default model ``flux``, overridable with ``IMAGE_MCP_IMAGE_MODEL``; optional ``IMAGE_MCP_IMAGE_SEED``).
"""
from __future__ import annotations

import asyncio
import base64
import io
import os
import time
from typing import Any
from urllib.parse import quote

from .config import clamp_int


def _provider() -> str:
    p = (os.environ.get("IMAGE_MCP_IMAGE_PROVIDER") or "openai").strip().lower()
    if p in ("pollinations", "free", "pollinations-free"):
        return "pollinations"
    return "openai"


def _api_key() -> str | None:
    return os.environ.get("IMAGE_MCP_IMAGE_API_KEY") or os.environ.get("OPENAI_API_KEY")


def is_configured() -> bool:
    return _provider() == "pollinations" or bool(_api_key())


def _to_png(data: bytes) -> bytes:
    """Normalise provider output (PNG/JPEG/WebP) to PNG bytes."""
    try:
        from PIL import Image

        with Image.open(io.BytesIO(data)) as img:
            if img.format == "PNG":
                return data
            buf = io.BytesIO()
            if img.mode not in ("RGB", "RGBA"):
                img = img.convert("RGBA" if "A" in img.getbands() else "RGB")
            img.save(buf, format="PNG")
            return buf.getvalue()
    except Exception as exc:
        raise RuntimeError(f"Image provider returned invalid image data: {exc}") from exc


async def _generate_openai(prompt: str, *, width: int, height: int) -> tuple[bytes, dict[str, Any]]:
    api_key = _api_key()
    base = (os.environ.get("IMAGE_MCP_IMAGE_API_BASE") or "https://api.openai.com/v1").rstrip("/")
    model = os.environ.get("IMAGE_MCP_IMAGE_MODEL") or "gpt-image-1"
    if not api_key:
        raise RuntimeError(
            "Photorealistic generation is not configured. Either set IMAGE_MCP_IMAGE_PROVIDER=pollinations "
            "(free, no API key), or set IMAGE_MCP_IMAGE_API_KEY (and optionally IMAGE_MCP_IMAGE_API_BASE / "
            "IMAGE_MCP_IMAGE_MODEL) to an OpenAI-compatible /images/generations API. "
            "For diagrams, posters, charts, 3D and procedural art use render_html / render_svg / render_chart / "
            "render_three / render_recipe / render_python instead (no API key needed)."
        )

    import httpx

    started = time.perf_counter()
    payload = {
        "model": model,
        "prompt": prompt,
        "size": f"{width}x{height}",
        "n": 1,
    }
    headers = {"Authorization": f"Bearer {api_key}", "Content-Type": "application/json"}
    async with httpx.AsyncClient(timeout=180.0) as client:
        try:
            resp = await client.post(f"{base}/images/generations", json=payload, headers=headers)
        except httpx.HTTPError as exc:
            raise RuntimeError(f"Image API request failed: {exc}") from exc
        if resp.status_code >= 400:
            detail = resp.text[:600]
            raise RuntimeError(f"Image API returned HTTP {resp.status_code}: {detail}")
        try:
            data = resp.json()
        except Exception as exc:
            raise RuntimeError(f"Image API returned invalid JSON: {resp.text[:400]}") from exc
        items = data.get("data") or []
        if not items:
            raise RuntimeError(f"Image API returned no images: {str(data)[:400]}")
        first = items[0]
        b64 = first.get("b64_json") or first.get("base64") or first.get("image")
        raw: bytes | None = None
        if b64:
            if isinstance(b64, str) and b64.startswith("data:"):
                b64 = b64.split(",", 1)[1]
            raw = base64.b64decode(b64)
        elif first.get("url"):
            img_resp = await client.get(first["url"])
            if img_resp.status_code >= 400:
                raise RuntimeError(f"Could not download generated image: HTTP {img_resp.status_code}")
            raw = img_resp.content
        if not raw:
            raise RuntimeError("Image API response contained neither b64_json nor url.")

    meta: dict[str, Any] = {
        "engine": "external-image-api",
        "provider": base,
        "model": model,
        "prompt": prompt,
        "render_ms": round((time.perf_counter() - started) * 1000),
        "warnings": [],
    }
    if first.get("revised_prompt"):
        meta["revised_prompt"] = first["revised_prompt"]
    return _to_png(raw), meta


async def _generate_pollinations(prompt: str, *, width: int, height: int) -> tuple[bytes, dict[str, Any]]:
    import httpx

    model = os.environ.get("IMAGE_MCP_IMAGE_MODEL") or "flux"
    started = time.perf_counter()
    params: dict[str, Any] = {
        "width": width,
        "height": height,
        "model": model,
        "nologo": "true",
    }
    seed = (os.environ.get("IMAGE_MCP_IMAGE_SEED") or "").strip()
    if seed:
        params["seed"] = seed
    url = f"https://image.pollinations.ai/prompt/{quote(prompt, safe='')}"
    headers = {"User-Agent": "image-mcp/1.0", "Accept": "image/*,*/*"}
    last_error = "no attempt made"
    async with httpx.AsyncClient(timeout=httpx.Timeout(150.0, connect=20.0), follow_redirects=True) as client:
        for attempt in range(3):
            try:
                resp = await client.get(url, params=params, headers=headers)
            except httpx.HTTPError as exc:
                last_error = f"{type(exc).__name__}: {exc}"
            else:
                ctype = resp.headers.get("content-type", "")
                if resp.status_code == 200 and ctype.startswith("image/") and len(resp.content) > 500:
                    meta: dict[str, Any] = {
                        "engine": "external-image-api",
                        "provider": "pollinations",
                        "model": model,
                        "prompt": prompt,
                        "render_ms": round((time.perf_counter() - started) * 1000),
                        "warnings": [
                            "Free Pollinations backend: output resolution may be capped (~0.6 MP) and a small "
                            "watermark may appear; configure an OpenAI-compatible provider key for watermark-free output."
                        ],
                    }
                    if seed:
                        meta["seed"] = seed
                    return _to_png(resp.content), meta
                if ctype.startswith("image/"):
                    last_error = f"HTTP {resp.status_code}: unexpected image response ({len(resp.content)} bytes)"
                else:
                    last_error = f"HTTP {resp.status_code} ({ctype or 'unknown content-type'}): {resp.text[:300]}"
                # 402/429 are rate-limit responses from the free tier: retry with a short backoff.
                if resp.status_code not in (402, 425, 429, 500, 502, 503, 504):
                    break
            if attempt < 2:
                await asyncio.sleep(4 + attempt * 3)
    raise RuntimeError(
        f"Pollinations image request failed ({last_error}). The free endpoint is rate-limited; retry shortly, "
        "or configure an OpenAI-compatible provider with IMAGE_MCP_IMAGE_API_KEY."
    )


async def generate_image(prompt: str, *, width: int = 1024, height: int = 1024) -> tuple[bytes, dict[str, Any]]:
    if not prompt or not prompt.strip():
        raise ValueError("prompt is empty.")
    width = clamp_int(width, 1024, 64, 2048)
    height = clamp_int(height, 1024, 64, 2048)
    if _provider() == "pollinations":
        return await _generate_pollinations(prompt, width=width, height=height)
    return await _generate_openai(prompt, width=width, height=height)
