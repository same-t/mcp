"""Generic HTML/CSS/JS frame-by-frame animation renderer."""
from __future__ import annotations

import time
from typing import Any

from .browser import browser_manager, inject_base_head, wait_for_page
from .config import clamp_float, clamp_int
from .outputs import build_video_result, resolve_output_path
from .video import encode_frames


async def render_html_animation(
    html: str,
    frame_js: str,
    *,
    width: int = 1280,
    height: int = 720,
    duration: float = 3.0,
    fps: int = 30,
    output_format: str = "mp4",
    scale: int = 1,
    background: str = "#0b0f14",
    allow_external: bool = False,
    wait_ms: int = 0,
    output_path: str | None = None,
    timeout_ms: int = 30000,
) -> list[Any]:
    if not html or not html.strip():
        raise ValueError("html is empty.")
    if not frame_js or not frame_js.strip():
        raise ValueError("frame_js is empty: provide JavaScript that updates the page for time t.")
    width = clamp_int(width, 1280, 64, 1920)
    height = clamp_int(height, 720, 64, 1920)
    fps = clamp_int(fps, 30, 5, 60)
    duration = clamp_float(duration, 3.0, 0.2, 20.0)
    frames = int(round(duration * fps))
    if frames > 360:
        frames = 360
        duration = frames / fps
    if frames < 2:
        frames = 2
    scale = clamp_int(scale, 1, 1, 2)
    fmt = (output_format or "mp4").strip().lower()
    if fmt not in ("mp4", "webm", "gif", "webp"):
        raise ValueError("output_format must be one of: mp4, webm, gif, webp")
    transparent = background.strip().lower() in ("transparent", "none", "")
    started = time.perf_counter()

    document = inject_base_head(
        html, background=background, transparent=transparent, freeze_animations=False
    )
    frame_bytes: list[bytes] = []
    events = None
    async with browser_manager.acquire():
        session = await browser_manager.open_page(
            document, width=width, height=height, scale=scale, allow_external=allow_external, timeout_ms=timeout_ms
        )
        events = session.events
        try:
            page = session.page
            await wait_for_page(page, wait_ms=wait_ms, timeout_ms=timeout_ms)
            page_err = await page.evaluate("() => window.__IMAGE_ERROR__ || null")
            if page_err:
                raise RuntimeError(f"Page script error: {str(page_err)[:1500]}")
            await page.evaluate(
                """(code) => {
                  const AsyncFunction = Object.getPrototypeOf(async function() {}).constructor;
                  window.__imageFrameFn__ = new AsyncFunction(
                    't', 'frame', 'frames', 'width', 'height', 'progress', 'duration', code
                  );
                }""",
                frame_js,
            )
            for i in range(frames):
                t = i / fps
                progress = i / (frames - 1) if frames > 1 else 0.0
                await page.evaluate(
                    """async (a) => {
                      await window.__imageFrameFn__(a.t, a.i, a.n, a.w, a.h, a.p, a.d);
                      await new Promise(r => requestAnimationFrame(() => requestAnimationFrame(() => r(true))));
                    }""",
                    {"t": t, "i": i, "n": frames, "w": width, "h": height, "p": progress, "d": duration},
                )
                shot = await page.screenshot(type="png", full_page=False, omit_background=transparent)
                frame_bytes.append(shot)
        finally:
            await session.close()

    ext = {"mp4": "mp4", "webm": "webm", "gif": "gif", "webp": "webp"}[fmt]
    video_path = resolve_output_path(output_path, "animation", ext)
    encode_frames(frame_bytes, fps=fps, output_format=fmt, path=video_path)
    poster_bytes = frame_bytes[len(frame_bytes) // 2]
    poster_path = video_path.with_name(video_path.stem + "-poster.png")
    poster_path.write_bytes(poster_bytes)

    warnings: list[str] = []
    if events is not None:
        for err in events.page_errors[:3]:
            warnings.append(f"JavaScript error: {err.splitlines()[0][:200]}")
        for c in [c for c in events.console if c["type"] == "error"][:3]:
            warnings.append(f"Console error: {c['text'][:200]}")

    meta: dict[str, Any] = {
        "path": str(video_path),
        "poster_path": str(poster_path),
        "format": fmt,
        "width": width * scale,
        "height": height * scale,
        "frames": frames,
        "fps": fps,
        "duration_s": round(frames / fps, 3),
        "bytes": video_path.stat().st_size,
        "render_ms": round((time.perf_counter() - started) * 1000),
        "engine": "html animation",
        "warnings": warnings,
    }
    return build_video_result(poster_bytes, meta)
