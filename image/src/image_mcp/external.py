"""Optional photorealistic image generation through an OpenAI-compatible API."""
from __future__ import annotations

import base64
import os
import time
from typing import Any

from .config import clamp_int


def is_configured() -> bool:
    return bool(os.environ.get("IMAGE_MCP_IMAGE_API_KEY") or os.environ.get("OPENAI_API_KEY"))


async def generate_image(prompt: str, *, width: int = 1024, height: int = 1024) -> tuple[bytes, dict[str, Any]]:
    if not prompt or not prompt.strip():
        raise ValueError("prompt is empty.")
    width = clamp_int(width, 1024, 64, 2048)
    height = clamp_int(height, 1024, 64, 2048)
    api_key = os.environ.get("IMAGE_MCP_IMAGE_API_KEY") or os.environ.get("OPENAI_API_KEY")
    base = (os.environ.get("IMAGE_MCP_IMAGE_API_BASE") or "https://api.openai.com/v1").rstrip("/")
    model = os.environ.get("IMAGE_MCP_IMAGE_MODEL") or "gpt-image-1"
    if not api_key:
        raise RuntimeError(
            "Photorealistic generation is not configured. Set IMAGE_MCP_IMAGE_API_KEY (and optionally "
            "IMAGE_MCP_IMAGE_API_BASE / IMAGE_MCP_IMAGE_MODEL) to an OpenAI-compatible /images/generations API. "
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
        png: bytes | None = None
        if b64:
            if isinstance(b64, str) and b64.startswith("data:"):
                b64 = b64.split(",", 1)[1]
            png = base64.b64decode(b64)
        elif first.get("url"):
            img_resp = await client.get(first["url"])
            if img_resp.status_code >= 400:
                raise RuntimeError(f"Could not download generated image: HTTP {img_resp.status_code}")
            png = img_resp.content
        if not png:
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
    return png, meta
