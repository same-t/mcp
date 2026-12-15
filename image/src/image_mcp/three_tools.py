"""Three.js (WebGL) scene templates + static/animated rendering."""
from __future__ import annotations

import asyncio
import base64
import json
import time
from pathlib import Path
from typing import Any

from .browser import browser_manager, inject_base_head, render_document
from .config import ASSET_PREFIX, clamp_float, clamp_int, normalize_format
from .outputs import build_video_result, resolve_output_path
from .themes import get_theme
from .video import encode_frames

_IMPORT_MAP = {
    "imports": {
        "three": f"{ASSET_PREFIX}three/three.module.js",
        "three/addons/": f"{ASSET_PREFIX}three/addons/",
    }
}

_COMMON_JS = r"""
import * as THREE from 'three';
import { RoomEnvironment } from 'three/addons/environments/RoomEnvironment.js';

const W = __W__, H = __H__, SCALE = __SCALE__, SEED = __SEED__;
const PALETTE = __PALETTE__;
const COLORS = __COLORS__;

function mulberry32(a) {
  return function() {
    a |= 0; a = a + 0x6D2B79F5 | 0;
    let t = Math.imul(a ^ a >>> 15, 1 | a);
    t = t + Math.imul(t ^ t >>> 7, 61 | t) ^ t;
    return ((t ^ t >>> 14) >>> 0) / 4294967296;
  };
}
const rand = mulberry32(SEED | 0);
const randRange = (a, b) => a + (b - a) * rand();
const randInt = (a, b) => Math.floor(randRange(a, b + 1));

const scene = new THREE.Scene();
let camera = new THREE.PerspectiveCamera(40, W / H, 0.1, 2000);
camera.position.set(4.2, 3.0, 6.2);
camera.lookAt(0, 0, 0);

const renderer = new THREE.WebGLRenderer({
  antialias: true,
  alpha: true,
  preserveDrawingBuffer: true,
  powerPreference: 'high-performance'
});
renderer.setPixelRatio(Math.min(window.devicePixelRatio || 1, SCALE));
renderer.setSize(W, H, false);
renderer.domElement.style.width = '100vw';
renderer.domElement.style.height = '100vh';
renderer.domElement.style.display = 'block';
renderer.outputColorSpace = THREE.SRGBColorSpace;
renderer.toneMapping = THREE.ACESFilmicToneMapping;
renderer.toneMappingExposure = 1.0;
renderer.shadowMap.enabled = true;
renderer.shadowMap.type = THREE.PCFSoftShadowMap;
document.body.appendChild(renderer.domElement);

const pmrem = new THREE.PMREMGenerator(renderer);
const envTexture = pmrem.fromScene(new RoomEnvironment(), 0.04).texture;
scene.environment = envTexture;
scene.environmentIntensity = 0.5;

const hemiLight = new THREE.HemisphereLight(0xffffff, 0x3a3f4a, 0.25);
const keyLight = new THREE.DirectionalLight(0xffffff, 1.7);
keyLight.position.set(5, 8, 6);
keyLight.castShadow = true;
keyLight.shadow.mapSize.set(2048, 2048);
keyLight.shadow.camera.near = 0.5;
keyLight.shadow.camera.far = 45;
keyLight.shadow.camera.left = -12;
keyLight.shadow.camera.right = 12;
keyLight.shadow.camera.top = 12;
keyLight.shadow.camera.bottom = -12;
keyLight.shadow.bias = -0.0004;
keyLight.shadow.normalBias = 0.02;
const fillLight = new THREE.DirectionalLight(0x9dbcff, 0.4);
fillLight.position.set(-6, 3, -4);
scene.add(hemiLight, keyLight, keyLight.target, fillLight);

const AsyncFunction = Object.getPrototypeOf(async function() {}).constructor;
"""

_STATIC_BODY_JS = r"""
try {
  await document.fonts.ready;
  const sceneFn = new AsyncFunction(
    'THREE', 'scene', 'camera', 'renderer', 'W', 'H', 'SCALE', 'width', 'height',
    'seed', 'rand', 'randRange', 'randInt', 'palette', 'PALETTE', 'colors', 'COLORS',
    'keyLight', 'fillLight', 'hemiLight', 'envTexture',
    __SCENE_JS__
  );
  const res = await sceneFn(
    THREE, scene, camera, renderer, W, H, SCALE, W, H, SEED, rand, randRange, randInt,
    PALETTE, PALETTE, COLORS, COLORS, keyLight, fillLight, hemiLight, envTexture
  );
  if (res && res.camera && res.camera.isCamera) camera = res.camera;
  if (camera && camera.isCamera) {
    camera.aspect = W / H;
    if (camera.updateProjectionMatrix) camera.updateProjectionMatrix();
  }
  if (res && typeof res.render === 'function') {
    await res.render(renderer, scene, camera);
  } else {
    renderer.render(scene, camera);
  }
  window.__THREE_INFO__ = {
    calls: renderer.info.render.calls,
    triangles: renderer.info.render.triangles,
    geometries: renderer.info.memory.geometries,
    textures: renderer.info.memory.textures,
    objects: scene.children.length,
    camera: camera && camera.type,
    webgl: 'ok'
  };
} catch (err) {
  window.__IMAGE_ERROR__ = (err && err.stack) ? err.stack : String(err);
}
window.__IMAGE_READY__ = true;
"""

_ANIM_BODY_JS = r"""
try {
  await document.fonts.ready;
  const sceneFn = new AsyncFunction(
    'THREE', 'scene', 'camera', 'renderer', 'W', 'H', 'SCALE', 'width', 'height',
    'seed', 'rand', 'randRange', 'randInt', 'palette', 'PALETTE', 'colors', 'COLORS',
    'keyLight', 'fillLight', 'hemiLight', 'envTexture',
    __SCENE_JS__
  );
  const res = await sceneFn(
    THREE, scene, camera, renderer, W, H, SCALE, W, H, SEED, rand, randRange, randInt,
    PALETTE, PALETTE, COLORS, COLORS, keyLight, fillLight, hemiLight, envTexture
  );
  if (res && res.camera && res.camera.isCamera) camera = res.camera;
  if (camera && camera.isCamera) {
    camera.aspect = W / H;
    if (camera.updateProjectionMatrix) camera.updateProjectionMatrix();
  }
  const frameFn = new AsyncFunction(
    'THREE', 'scene', 'camera', 'renderer', 'W', 'H', 'width', 'height',
    'seed', 'rand', 'randRange', 'randInt', 'palette', 'PALETTE', 'colors', 'COLORS',
    'keyLight', 'fillLight', 'hemiLight', 'envTexture',
    't', 'frame', 'frames', 'progress', 'duration',
    __FRAME_JS__
  );
  window.__step__ = async (t, frame, frames, progress, duration) => {
    await frameFn(
      THREE, scene, camera, renderer, W, H, W, H,
      SEED, rand, randRange, randInt, PALETTE, PALETTE, COLORS, COLORS,
      keyLight, fillLight, hemiLight, envTexture,
      t, frame, frames, progress, duration
    );
    if (res && typeof res.render === 'function') {
      await res.render(renderer, scene, camera);
    } else {
      renderer.render(scene, camera);
    }
    return renderer.domElement.toDataURL('image/png');
  };
} catch (err) {
  window.__IMAGE_ERROR__ = (err && err.stack) ? err.stack : String(err);
}
window.__IMAGE_READY__ = true;
"""


def _js(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False).replace("</", "<\\/")


def _build_three_html(
    *,
    width: int,
    height: int,
    scale: int,
    seed: int,
    theme: str,
    background: str,
    body_js: str,
    extra_replacements: dict[str, Any] | None = None,
) -> str:
    colors = get_theme(theme)
    palette = list(colors["palette"])  # type: ignore[arg-type]
    colors_js = {
        "bg": colors["bg"],
        "ink": colors["ink"],
        "muted": colors["muted"],
        "grid": colors["grid"],
        "accent": colors["accent"],
        "palette": palette,
    }
    common = _COMMON_JS
    for key, value in (
        ("__W__", _js(width)),
        ("__H__", _js(height)),
        ("__SCALE__", _js(scale)),
        ("__SEED__", _js(int(seed))),
        ("__PALETTE__", _js(palette)),
        ("__COLORS__", _js(colors_js)),
    ):
        common = common.replace(key, value)
    body = body_js
    for key, value in (extra_replacements or {}).items():
        body = body.replace(key, _js(value))
    transparent = background.strip().lower() in ("transparent", "none", "")
    bg_css = "transparent" if transparent else background
    return f"""<!doctype html>
<html><head><meta charset="utf-8">
<link rel="stylesheet" href="/__assets__/fonts.css">
<style>
html,body{{margin:0;padding:0;width:100%;height:100%;background:{bg_css};overflow:hidden;}}
canvas{{display:block;}}
</style>
<script type="importmap">{_js(_IMPORT_MAP)}</script>
</head><body>
<script type="module">
{common}
{body}
</script>
</body></html>"""


def build_three_static_html(*, width, height, scale, seed, theme, background, scene_js) -> str:
    return _build_three_html(
        width=width,
        height=height,
        scale=scale,
        seed=seed,
        theme=theme,
        background=background,
        body_js=_STATIC_BODY_JS,
        extra_replacements={"__SCENE_JS__": scene_js},
    )


def build_three_animation_html(
    *, width, height, scale, seed, theme, background, scene_js, frame_js
) -> str:
    return _build_three_html(
        width=width,
        height=height,
        scale=scale,
        seed=seed,
        theme=theme,
        background=background,
        body_js=_ANIM_BODY_JS,
        extra_replacements={"__SCENE_JS__": scene_js, "__FRAME_JS__": frame_js},
    )


async def render_three(
    scene_js: str,
    *,
    width: int = 1280,
    height: int = 720,
    scale: int = 2,
    background: str = "#0b0f14",
    seed: int = 42,
    theme: str = "midnight",
    timeout_ms: int = 45000,
    allow_external: bool = False,
) -> tuple[bytes, dict[str, Any]]:
    if not scene_js or not scene_js.strip():
        raise ValueError("scene_js is empty: provide JavaScript that builds your Three.js scene.")
    width = clamp_int(width, 1280, 64, 1920)
    height = clamp_int(height, 720, 64, 1920)
    scale = clamp_int(scale, 2, 1, 3)
    if width * scale > 4096:
        scale = max(1, 4096 // width)
    if height * scale > 4096:
        scale = max(1, 4096 // height)
    get_theme(theme)  # validate early
    transparent = background.strip().lower() in ("transparent", "none", "")
    html = build_three_static_html(
        width=width,
        height=height,
        scale=scale,
        seed=seed,
        theme=theme,
        background=background,
        scene_js=scene_js,
    )
    png, meta = await render_document(
        html,
        width=width,
        height=height,
        scale=scale,
        background="transparent" if transparent else background,
        transparent=transparent,
        freeze_animations=False,
        ready_js="() => window.__IMAGE_READY__ === true",
        timeout_ms=timeout_ms,
        diagnostics=False,
        allow_external=allow_external,
        omit_request_warnings=True,
        prebuilt_html=True,
    )
    meta.update(
        {
            "engine": "three.js",
            "logical_width": width,
            "logical_height": height,
            "scale": scale,
            "seed": seed,
            "theme": theme,
        }
    )
    return png, meta


async def render_three_animation(
    scene_js: str,
    frame_js: str,
    *,
    width: int = 1280,
    height: int = 720,
    duration: float = 4.0,
    fps: int = 30,
    scale: int = 1,
    background: str = "#0b0f14",
    seed: int = 42,
    theme: str = "midnight",
    output_format: str = "mp4",
    output_path: str | None = None,
    timeout_ms: int = 45000,
) -> list[Any]:
    if not scene_js or not scene_js.strip():
        raise ValueError("scene_js is empty.")
    if not frame_js or not frame_js.strip():
        raise ValueError("frame_js is empty: provide JavaScript that animates per frame.")
    width = clamp_int(width, 1280, 64, 1920)
    height = clamp_int(height, 720, 64, 1920)
    fps = clamp_int(fps, 30, 5, 60)
    duration = clamp_float(duration, 4.0, 0.2, 20.0)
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
    get_theme(theme)
    transparent = background.strip().lower() in ("transparent", "none", "")
    started = time.perf_counter()

    html = build_three_animation_html(
        width=width,
        height=height,
        scale=scale,
        seed=seed,
        theme=theme,
        background=background,
        scene_js=scene_js,
        frame_js=frame_js,
    )
    document = inject_base_head(
        html, background=background, transparent=transparent, freeze_animations=False
    )

    frame_bytes: list[bytes] = []
    async with browser_manager.acquire():
        session = await browser_manager.open_page(
            document, width=width, height=height, scale=scale, allow_external=False, timeout_ms=timeout_ms
        )
        try:
            page = session.page
            await page.wait_for_function("() => window.__IMAGE_READY__ === true", timeout=timeout_ms)
            err = await page.evaluate("() => window.__IMAGE_ERROR__ || null")
            if err:
                raise RuntimeError(f"Scene setup error: {str(err)[:1800]}")
            for i in range(frames):
                t = i / fps
                progress = i / (frames - 1) if frames > 1 else 0.0
                data_url = await asyncio.wait_for(
                    page.evaluate(
                        "async (a) => await window.__step__(a.t, a.i, a.n, a.p, a.d)",
                        {"t": t, "i": i, "n": frames, "p": progress, "d": duration},
                    ),
                    timeout=90,
                )
                if not isinstance(data_url, str) or "," not in data_url:
                    raise RuntimeError("Frame capture failed: canvas returned no image data")
                frame_bytes.append(base64.b64decode(data_url.split(",", 1)[1]))
        finally:
            await session.close()

    ext = {"mp4": "mp4", "webm": "webm", "gif": "gif", "webp": "webp"}[fmt]
    video_path = resolve_output_path(output_path, "three-animation", ext)
    encode_frames(frame_bytes, fps=fps, output_format=fmt, path=video_path)
    poster_bytes = frame_bytes[len(frame_bytes) // 2]
    poster_path = video_path.with_name(video_path.stem + "-poster.png")
    poster_path.write_bytes(poster_bytes)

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
        "engine": "three.js animation",
        "warnings": [],
    }
    return build_video_result(poster_bytes, meta)
