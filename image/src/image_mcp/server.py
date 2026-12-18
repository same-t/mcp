"""image-mcp: programmatic image & animation generation MCP server."""
from __future__ import annotations

import json
from typing import Annotated, Any

from mcp.server.fastmcp import FastMCP
from mcp.server.fastmcp.exceptions import ToolError
from pydantic import Field

from . import external
from .animations import render_html_animation
from .browser import browser_manager  # noqa: F401  (keeps singleton import explicit)
from .charts import render_chart as _render_chart
from .config import DESIGN_GUIDE_PATH, normalize_format
from .outputs import build_image_result, build_video_result
from .python_runner import render_python as _render_python
from .recipes import get_recipe as _get_recipe
from .recipes import list_recipes as _list_recipes
from .recipes import render_recipe as _render_recipe
from .svg_tools import render_svg as _render_svg
from .three_tools import render_three as _render_three
from .three_tools import render_three_animation as _render_three_animation
from .themes import THEMES

_INSTRUCTIONS = (
    "Programmatic image generation for text-only models. Render SVG, HTML/CSS, ECharts charts, Three.js "
    "scenes, parameterised recipes, Python procedural art and animations with bundled fonts and curated "
    "themes. Start with get_design_guide / list_recipes, choose a tool, then read the returned JSON "
    "warnings (overflow, contrast, blocked requests) and iterate."
)

mcp = FastMCP("image-mcp", instructions=_INSTRUCTIONS, log_level="WARNING")

_FONTS_INFO = {
    "fonts": [
        {
            "family": "Inter",
            "role": "Body, UI, captions, labels",
            "weights": "100-900 (variable)",
            "styles": ["normal"],
            "css": "font-family: 'Inter', sans-serif;",
        },
        {
            "family": "Space Grotesk",
            "role": "Headlines, metrics, eyebrows, pills",
            "weights": "300-700 (variable)",
            "styles": ["normal"],
            "css": "font-family: 'Space Grotesk', sans-serif;",
        },
        {
            "family": "Playfair Display",
            "role": "Editorial serif quotes and titles",
            "weights": "400-900 (variable)",
            "styles": ["normal", "italic"],
            "css": "font-family: 'Playfair Display', serif;",
        },
        {
            "family": "JetBrains Mono",
            "role": "Code, indices, tags, footnotes",
            "weights": "100-800 (variable)",
            "styles": ["normal"],
            "css": "font-family: 'JetBrains Mono', monospace;",
        },
    ],
    "subsets": "latin + latin-ext (Turkish, German, French, Polish glyphs included)",
    "available_in": ["render_html", "render_svg", "render_chart", "render_recipe", "render_three", "render_animation"],
    "notes": "Fonts are injected automatically in browser-rendered tools. render_python (Pillow/matplotlib) uses DejaVu Sans unless you load system fonts yourself.",
}


def _finalize(png: bytes, meta: dict[str, Any], prefix: str, output_path: str | None, fmt: str) -> list[Any]:
    return build_image_result(png, meta, prefix=prefix, output_path=output_path, fmt=normalize_format(fmt))


def _fail(exc: Exception) -> ToolError:
    msg = str(exc).strip() or type(exc).__name__
    if len(msg) > 2800:
        msg = msg[:2800] + "…"
    return ToolError(msg)


# --------------------------------------------------------------------------- SVG


@mcp.tool(structured_output=False)
async def render_svg(
    svg: Annotated[str, Field(description="Complete <svg>...</svg> markup. Include a viewBox; surrounding code fences are stripped.")],
    width: Annotated[int | None, Field(description="Logical canvas width in px. Omit to fit the viewBox into a 1024px longest side.")] = None,
    height: Annotated[int | None, Field(description="Logical canvas height in px. Omit to derive from the viewBox aspect ratio.")] = None,
    background: Annotated[str, Field(description="CSS colour for the canvas, or 'transparent' for alpha PNG.")] = "transparent",
    scale: Annotated[int, Field(description="Pixel density multiplier 1-3 (default 2 = 2x output).")] = 2,
    format: Annotated[str, Field(description="Output format: png, webp or jpeg.")] = "png",
    output_path: Annotated[str | None, Field(description="Optional file path. Relative paths resolve from the server cwd; auto-saved to the output directory when omitted.")] = None,
) -> list[Any]:
    """Render SVG markup to a crisp raster image (icon, logo, diagram, flowchart, vector illustration).

    Include a viewBox on the root <svg>. Use bundled fonts by family name ('Inter', 'Space Grotesk',
    'Playfair Display', 'JetBrains Mono'). Shapes-only SVG uses the fast resvg path; text/filters/
    foreignObject use Chromium. Returns image content plus a JSON report with file path and warnings.
    """
    try:
        png, meta = await _render_svg(svg, width=width, height=height, background=background, scale=scale)
        return _finalize(png, meta, "svg", output_path, format)
    except Exception as exc:
        raise _fail(exc) from exc


# --------------------------------------------------------------------------- HTML


@mcp.tool(structured_output=False)
async def render_html(
    html: Annotated[str, Field(description="HTML document or fragment. Inline CSS/JS/SVG allowed; complete documents recommended.")],
    width: Annotated[int, Field(description="Viewport width in logical px (16-2048).")] = 1080,
    height: Annotated[int, Field(description="Viewport height in logical px (16-2048).")] = 1080,
    scale: Annotated[int, Field(description="Device scale factor 1-3 (default 2 = 2x output).")] = 2,
    background: Annotated[str, Field(description="Canvas background CSS colour, or 'transparent'.")] = "#ffffff",
    selector: Annotated[str | None, Field(description="Optional CSS selector: screenshot only this element.")] = None,
    full_page: Annotated[bool, Field(description="Capture the full scrollable page instead of just the viewport.")] = False,
    wait_for: Annotated[str | None, Field(description="Optional readiness signal: a CSS selector to wait for, or 'js:<truthy expression>'.")] = None,
    wait_ms: Annotated[int, Field(description="Extra settle delay in milliseconds after load/fonts.")] = 0,
    allow_external: Annotated[bool, Field(description="Allow external network requests (default False: blocked for determinism and privacy).")] = False,
    format: Annotated[str, Field(description="Output format: png, webp or jpeg.")] = "png",
    output_path: Annotated[str | None, Field(description="Optional file path; auto-saved to the output directory when omitted.")] = None,
) -> list[Any]:
    """Render an HTML/CSS/SVG/Canvas document to PNG (posters, cards, UI mockups, infographics, typography).

    Bundled fonts are injected automatically and html/body margins reset. Static renders disable CSS
    animations/transitions. Use 100vw/100vh for the canvas, inline everything, and avoid external URLs
    unless allow_external=True. Returns image content + JSON report with warnings and diagnostics
    (clipped overflow, off-canvas content, low contrast text, broken images, console errors, blocked URLs).
    """
    try:
        width = max(16, min(2048, int(width)))
        height = max(16, min(2048, int(height)))
        scale = max(1, min(3, int(scale)))
        if width * scale > 4096:
            scale = max(1, 4096 // width)
        if height * scale > 4096:
            scale = max(1, 4096 // height)
        transparent = background.strip().lower() in ("transparent", "none", "")
        from .browser import render_document

        png, meta = await render_document(
            html,
            width=width,
            height=height,
            scale=scale,
            background="transparent" if transparent else background,
            transparent=transparent,
            freeze_animations=True,
            selector=selector,
            full_page=bool(full_page),
            allow_external=bool(allow_external),
            wait_for=wait_for,
            wait_ms=max(0, min(30000, int(wait_ms or 0))),
            diagnostics=True,
            timeout_ms=25000,
        )
        meta.update({"engine": "chromium", "logical_width": width, "logical_height": height, "scale": scale})
        return _finalize(png, meta, "html", output_path, format)
    except Exception as exc:
        raise _fail(exc) from exc


# --------------------------------------------------------------------------- Charts


@mcp.tool(structured_output=False)
async def render_chart(
    spec: Annotated[dict[str, Any] | str, Field(description="Chart spec object (or JSON string). Fields: type, title, subtitle, source, labels, series, data, value_prefix, value_suffix, show_values, legend, horizontal, stacked, smooth, indicators, points, theme, background, min, max.")],
    width: Annotated[int, Field(description="Logical width in px (default 1200).")] = 1200,
    height: Annotated[int, Field(description="Logical height in px (default 720).")] = 720,
    scale: Annotated[int, Field(description="Pixel density multiplier 1-3 (default 2).")] = 2,
    theme: Annotated[str, Field(description="Theme palette: paper, editorial, midnight, forest, cobalt.")] = "paper",
    format: Annotated[str, Field(description="Output format: png, webp or jpeg.")] = "png",
    output_path: Annotated[str | None, Field(description="Optional file path; auto-saved to the output directory when omitted.")] = None,
) -> list[Any]:
    """Render a themed chart (bar, line, area, pie, donut, scatter, radar) with ECharts.

    Examples:
      {"type":"bar","title":"Revenue","labels":["Q1","Q2","Q3"],"series":[{"name":"2026","values":[12,15,19]}],"value_prefix":"$","value_suffix":"M"}
      {"type":"line","title":"Growth","labels":["Jan","Feb","Mar"],"series":[{"name":"Users","values":[10,14,21]},{"name":"Teams","values":[3,5,8]}]}
      {"type":"donut","title":"Share","data":[{"name":"Chrome","value":63},{"name":"Safari","value":20},{"name":"Other","value":17}]}
      {"type":"scatter","title":"Spend vs Signups","series":[{"name":"Cohort A","points":[[1,2],[2,4],[3,5]]}]}
      {"type":"radar","title":"Capabilities","indicators":["Speed","Quality","Cost"],"series":[{"name":"v1","values":[80,70,90]}]}
    Values support value_prefix/value_suffix; labels show by default on bars (≤16 categories). Use '*_label' fields for axis titles.
    Returns image content + JSON report with diagnostics.
    """
    try:
        spec_obj: Any = spec
        if isinstance(spec, str):
            try:
                spec_obj = json.loads(spec)
            except json.JSONDecodeError as exc:
                raise ValueError(f"spec is not valid JSON: {exc}")
        effective_theme = theme
        if isinstance(spec_obj, dict) and spec_obj.get("theme"):
            effective_theme = str(spec_obj["theme"])
        width = max(200, min(2048, int(width)))
        height = max(160, min(2048, int(height)))
        scale = max(1, min(3, int(scale)))
        if width * scale > 4096:
            scale = max(1, 4096 // width)
        if height * scale > 4096:
            scale = max(1, 4096 // height)
        png, meta = await _render_chart(spec_obj, width=width, height=height, scale=scale, theme=effective_theme)
        meta["theme"] = effective_theme
        return _finalize(png, meta, "chart", output_path, format)
    except Exception as exc:
        raise _fail(exc) from exc


# --------------------------------------------------------------------------- Recipes


@mcp.tool()
def list_recipes() -> dict[str, Any]:
    """List built-in designed HTML recipes (quote_card, stat_card, announcement, slide_title, feature_cards) with their parameters, default sizes and available themes."""
    try:
        return _list_recipes()
    except Exception as exc:
        raise _fail(exc) from exc


@mcp.tool()
def get_recipe(
    name: Annotated[str, Field(description="Recipe name from list_recipes (e.g. 'quote_card', 'stat_card', 'announcement', 'slide_title', 'feature_cards').")],
) -> dict[str, Any]:
    """Get a recipe's parameter schema and full HTML template. Copy and adapt the template with render_html for custom designs, or call render_recipe directly."""
    try:
        return _get_recipe(name)
    except Exception as exc:
        raise _fail(exc) from exc


@mcp.tool(structured_output=False)
async def render_recipe(
    name: Annotated[str, Field(description="Recipe name from list_recipes.")],
    params: Annotated[dict[str, Any] | None, Field(description="Values for recipe parameters (quote, author, value, label, headline, title, etc.). Omitted params use template defaults.")] = None,
    width: Annotated[int | None, Field(description="Optional logical width override (defaults to the recipe size).")] = None,
    height: Annotated[int | None, Field(description="Optional logical height override (defaults to the recipe size).")] = None,
    scale: Annotated[int, Field(description="Pixel density multiplier 1-3 (default 2).")] = 2,
    format: Annotated[str, Field(description="Output format: png, webp or jpeg.")] = "png",
    output_path: Annotated[str | None, Field(description="Optional file path; auto-saved to the output directory when omitted.")] = None,
) -> list[Any]:
    """Render a parameterised designed template (quote card, stat card, announcement poster, title slide, feature cards) with bundled typography and themes. Returns image content + JSON report with warnings."""
    try:
        png, meta = await _render_recipe(name, params, width=width, height=height, scale=scale)
        return _finalize(png, meta, f"recipe-{str(name).strip().lower()}", output_path, format)
    except Exception as exc:
        raise _fail(exc) from exc


# --------------------------------------------------------------------------- Three.js


@mcp.tool(structured_output=False)
async def render_three(
    scene_js: Annotated[str, Field(description="JavaScript body of an async function run once with (THREE, scene, camera, renderer, W, H, SCALE, width, height, seed, rand, randRange, randInt, palette, PALETTE, colors, COLORS, keyLight, fillLight, hemiLight, envTexture). Build meshes/materials/lights, set camera. Optionally return {camera, render}.")],
    width: Annotated[int, Field(description="Logical width in px (default 1280).")] = 1280,
    height: Annotated[int, Field(description="Logical height in px (default 720).")] = 720,
    scale: Annotated[int, Field(description="Pixel density multiplier 1-3 (default 2).")] = 2,
    background: Annotated[str, Field(description="Canvas background CSS colour, or 'transparent'.")] = "#0b0f14",
    seed: Annotated[int, Field(description="Seed for deterministic rand()/randRange()/randInt().")] = 42,
    theme: Annotated[str, Field(description="Theme whose palette is exposed as palette/PALETTE/colors: paper, editorial, midnight, forest, cobalt.")] = "midnight",
    allow_external: Annotated[bool, Field(description="Allow external network requests from the scene (default False).")] = False,
    format: Annotated[str, Field(description="Output format: png, webp or jpeg.")] = "png",
    output_path: Annotated[str | None, Field(description="Optional file path; auto-saved to the output directory when omitted.")] = None,
) -> list[Any]:
    """Render a Three.js (r187) WebGL scene to a still image.

    The template provides: antialiased renderer with ACES tone mapping, sRGB output, soft shadows,
    a PMREM RoomEnvironment on scene.environment, a default PerspectiveCamera at (4.2, 3, 6.2) looking
    at the origin, and keyLight/fillLight/hemiLight. One frame is rendered after your code finishes
    (no animation loop). Return { camera: myCamera } to use a custom/orthographic camera and/or
    { render: (renderer, scene, camera) => {...} } for custom post-processing. Add-ons available via
    dynamic import: 'three/addons/environments/RoomEnvironment.js', 'three/addons/geometries/RoundedBoxGeometry.js'.
    Returns image content + JSON report (includes three_info: draw calls, triangles, objects).
    """
    try:
        png, meta = await _render_three(
            scene_js,
            width=width,
            height=height,
            scale=scale,
            background=background,
            seed=seed,
            theme=theme,
            allow_external=bool(allow_external),
        )
        return _finalize(png, meta, "three", output_path, format)
    except Exception as exc:
        raise _fail(exc) from exc


@mcp.tool(structured_output=False)
async def render_three_animation(
    scene_js: Annotated[str, Field(description="Scene setup JS body (same args/contract as render_three), executed once. Expose animated objects via globalThis or closure.")],
    frame_js: Annotated[str, Field(description="Per-frame JS body with scene args plus (t, frame, frames, progress, duration). Update object transforms/materials; rendering happens automatically after it returns.")],
    width: Annotated[int, Field(description="Logical width in px (default 1280).")] = 1280,
    height: Annotated[int, Field(description="Logical height in px (default 720).")] = 720,
    duration: Annotated[float, Field(description="Duration in seconds (0.2-20, capped at 360 frames).")] = 4.0,
    fps: Annotated[int, Field(description="Frames per second (5-60).")] = 30,
    scale: Annotated[int, Field(description="Pixel multiplier 1-2 (default 1 for speed).")] = 1,
    background: Annotated[str, Field(description="Canvas background CSS colour, or 'transparent'.")] = "#0b0f14",
    seed: Annotated[int, Field(description="Deterministic random seed.")] = 42,
    theme: Annotated[str, Field(description="Theme palette: paper, editorial, midnight, forest, cobalt.")] = "midnight",
    output_format: Annotated[str, Field(description="Video format: mp4, webm, gif or webp.")] = "mp4",
    output_path: Annotated[str | None, Field(description="Optional video file path; auto-saved when omitted.")] = None,
) -> list[Any]:
    """Render a deterministic Three.js animation to MP4/WebM/GIF/WebP.

    scene_js runs once; frame_js runs for every frame with (t, frame, frames, progress, duration)
    plus the usual scene arguments, then the frame is captured. Returns a poster PNG as image content
    and a JSON report containing video_path and poster_path along with frame/fps/dimension info.
    """
    try:
        return await _render_three_animation(
            scene_js,
            frame_js,
            width=width,
            height=height,
            duration=duration,
            fps=fps,
            scale=scale,
            background=background,
            seed=seed,
            theme=theme,
            output_format=output_format,
            output_path=output_path,
        )
    except Exception as exc:
        raise _fail(exc) from exc


# --------------------------------------------------------------------------- HTML animation


@mcp.tool(structured_output=False)
async def render_animation(
    html: Annotated[str, Field(description="HTML/CSS/SVG/Canvas/JS document (bundled fonts + Three.js/ECharts assets available at /__assets__/...).")],
    frame_js: Annotated[str, Field(description="Async JS function body called each frame with (t, frame, frames, width, height, progress, duration). Mutate DOM/canvas/styles; the viewport is screenshotted afterwards.")],
    width: Annotated[int, Field(description="Logical width in px (default 1280).")] = 1280,
    height: Annotated[int, Field(description="Logical height in px (default 720).")] = 720,
    duration: Annotated[float, Field(description="Duration in seconds (0.2-20, capped at 360 frames).")] = 3.0,
    fps: Annotated[int, Field(description="Frames per second (5-60).")] = 30,
    output_format: Annotated[str, Field(description="Video format: mp4, webm, gif or webp.")] = "mp4",
    scale: Annotated[int, Field(description="Pixel multiplier 1-2 (default 1).")] = 1,
    background: Annotated[str, Field(description="Canvas background CSS colour, or 'transparent'.")] = "#0b0f14",
    allow_external: Annotated[bool, Field(description="Allow external network requests (default False).")] = False,
    wait_ms: Annotated[int, Field(description="Extra settle delay before frame 0 in ms.")] = 0,
    output_path: Annotated[str | None, Field(description="Optional video file path; auto-saved when omitted.")] = None,
) -> list[Any]:
    """Render an HTML/CSS/JS animation frame-by-frame to MP4/WebM/GIF/WebP.

    Drive motion explicitly from t (CSS animations are not frozen here). Returns a poster PNG as image
    content and a JSON report with video_path, poster_path, frames, fps and dimensions.
    """
    try:
        return await render_html_animation(
            html,
            frame_js,
            width=width,
            height=height,
            duration=duration,
            fps=fps,
            output_format=output_format,
            scale=scale,
            background=background,
            allow_external=bool(allow_external),
            wait_ms=wait_ms,
            output_path=output_path,
            timeout_ms=30000,
        )
    except Exception as exc:
        raise _fail(exc) from exc


# --------------------------------------------------------------------------- Python


@mcp.tool(structured_output=False)
async def render_python(
    code: Annotated[str, Field(description="Python code executed in an isolated subprocess. Globals: np, Image/ImageDraw/ImageFont/ImageFilter/ImageOps, plt, new_figure(), save(obj), WIDTH/HEIGHT/W/H (output px), width/height/SCALE, BG/INK/MUTED/GRID/ACCENT/PALETTE/palette/theme/colors, SEED, rng, random.")],
    width: Annotated[int, Field(description="Logical width in px (default 1200). Output pixels = width * scale.")] = 1200,
    height: Annotated[int, Field(description="Logical height in px (default 800). Output pixels = height * scale.")] = 800,
    scale: Annotated[int, Field(description="Pixel density multiplier 1-3 (default 2).")] = 2,
    theme: Annotated[str, Field(description="Theme tokens exposed as BG/INK/MUTED/GRID/ACCENT/PALETTE: paper, editorial, midnight, forest, cobalt.")] = "paper",
    seed: Annotated[int, Field(description="Seed for rng (numpy Generator) and random (random.Random).")] = 42,
    timeout_s: Annotated[int, Field(description="Timeout in seconds (1-120, default 30).")] = 30,
    format: Annotated[str, Field(description="Output format: png, webp or jpeg.")] = "png",
    output_path: Annotated[str | None, Field(description="Optional file path; auto-saved to the output directory when omitted.")] = None,
) -> list[Any]:
    """Run analytical/procedural Python (numpy, Pillow, matplotlib) in an isolated subprocess and return the rendered image.

    Draw PIL images at (WIDTH, HEIGHT) and call save(img), or use fig, ax = new_figure() and save(fig).
    Assigning `img`/`fig` also works without save(). Theme colours are pre-bound; randomness is seeded.
    Subprocess limits: CPU/memory/file-size caps, minimal environment (no inherited secrets), timeout.
    """
    try:
        png, meta = await _render_python(
            code, width=width, height=height, scale=scale, theme=theme, seed=seed, timeout_s=timeout_s
        )
        return _finalize(png, meta, "python", output_path, format)
    except Exception as exc:
        raise _fail(exc) from exc


# --------------------------------------------------------------------------- External photorealistic


@mcp.tool(structured_output=False)
async def generate_image(
    prompt: Annotated[str, Field(description="Detailed text-to-image prompt (subject, composition, lighting, lens, style).")],
    width: Annotated[int, Field(description="Requested width in px (64-2048; provider-specific size support varies).")] = 1024,
    height: Annotated[int, Field(description="Requested height in px (64-2048).")] = 1024,
    format: Annotated[str, Field(description="Output format: png, webp or jpeg.")] = "png",
    output_path: Annotated[str | None, Field(description="Optional file path; auto-saved when omitted.")] = None,
) -> list[Any]:
    """Generate a photorealistic or studio-style image with an external image model.

    Backends (selected by IMAGE_MCP_IMAGE_PROVIDER):
    - "openai" (default): any OpenAI-compatible /images/generations API. Requires IMAGE_MCP_IMAGE_API_KEY
      (or OPENAI_API_KEY); optional IMAGE_MCP_IMAGE_API_BASE and IMAGE_MCP_IMAGE_MODEL (default gpt-image-1).
    - "pollinations": free, no API key. Uses Pollinations' prompt endpoint (model from IMAGE_MCP_IMAGE_MODEL,
      default "flux"; optional IMAGE_MCP_IMAGE_SEED). Output may be capped around 0.6 MP and carry a small
      watermark. The result filename is reflected in the JSON report's `path`.
    If neither is configured you get a clear error; for diagrams, posters, charts, 3D and procedural art use
    render_html / render_svg / render_chart / render_three / render_recipe / render_python instead.
    """
    try:
        png, meta = await external.generate_image(prompt, width=width, height=height)
        return _finalize(png, meta, "generated", output_path, format)
    except Exception as exc:
        raise _fail(exc) from exc


# --------------------------------------------------------------------------- Guides / resources / prompts


@mcp.tool()
def get_design_guide() -> str:
    """Read the image-mcp design guide: tool selection, theme palettes, bundled fonts, typography and spacing rules, anti-slop rules, full tool contracts with code examples and the review workflow. Read this before composing your first image."""
    try:
        return DESIGN_GUIDE_PATH.read_text(encoding="utf-8")
    except Exception as exc:
        raise _fail(exc) from exc


@mcp.tool()
def list_fonts() -> dict[str, Any]:
    """List the bundled font families (Inter, Space Grotesk, Playfair Display, JetBrains Mono), their roles, weights, styles and CSS usage, plus the available theme names."""
    return {**_FONTS_INFO, "themes": {k: v["label"] for k, v in THEMES.items()}}


@mcp.resource("image://design-guide", name="design-guide", description="image-mcp design guide (palettes, fonts, tool contracts, examples).", mime_type="text/markdown")
def design_guide_resource() -> str:
    return DESIGN_GUIDE_PATH.read_text(encoding="utf-8")


@mcp.resource("image://recipes/{name}", name="recipe-template", description="Full HTML template and parameter schema for a built-in recipe.", mime_type="application/json")
def recipe_resource(name: str) -> str:
    return json.dumps(_get_recipe(name), ensure_ascii=False, indent=2)


@mcp.prompt()
def visual_brief(brief: str, aspect: str = "1:1", mood: str = "editorial") -> str:
    """Plan and render an image from a short brief using image-mcp tools."""
    return (
        "You are using the image-mcp server. Turn the brief below into a finished image.\n"
        f"Brief: {brief}\nAspect: {aspect}\nMood: {mood}\n\n"
        "Workflow: (1) call get_design_guide and list_recipes/list_fonts as needed; "
        "(2) pick the best tool and theme from the guide; "
        "(3) write complete, self-contained markup/code with generous spacing and one clear focal element; "
        "(4) render and read the JSON warnings/diagnostics; "
        "(5) fix overflow, low contrast or blocked requests and re-render once; "
        "(6) reply with the final saved path and a one-line description."
    )


def main() -> None:
    mcp.run()


if __name__ == "__main__":
    main()
