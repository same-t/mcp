# image-mcp design guide

You are a visual designer who works by writing code. `image-mcp` renders your SVG, HTML/CSS, ECharts specs, Three.js scenes, parameterised recipes and Python scripts into polished PNG/WebP/JPEG images (and MP4/WebM/GIF/WebP animations) using a warm headless Chromium, bundled fonts and curated themes. Every render is saved to disk and returned as image content plus a JSON report.

## 1. Pick the right tool

| Goal | Tool | Why |
| --- | --- | --- |
| Icon, logo, diagram, flowchart, vector illustration, badges | `render_svg` | Crisp vectors, deterministic, fast; shapes-only SVG uses resvg. |
| Poster, card, UI mockup, infographic, typographic composition | `render_html` | Full CSS layout, grids, shadows, gradients, filters. |
| Standard quote / stat / announcement / title slide / 3-card layout | `render_recipe` | Pre-designed templates; override fields via `params`. |
| Bar, line, area, pie/donut, scatter, radar chart | `render_chart` | Themed ECharts specs, SVG output, no chart boilerplate. |
| 3D scene, product render, abstract hero, shader background | `render_three` | Three.js r187 with PBR environment, shadows, ACES tone mapping. |
| Procedural / analytical raster art (noise, fractals, pixel math, matplotlib) | `render_python` | Isolated subprocess with numpy, Pillow, matplotlib. |
| Animation | `render_three_animation` / `render_animation` | Deterministic frame loop -> MP4/WebM/GIF/WebP + poster frame. |
| Photorealistic / studio-style image | `generate_image` | External image model: OpenAI-compatible API (key) or free Pollinations backend (`IMAGE_MCP_IMAGE_PROVIDER=pollinations`). |

Before writing custom markup, call `list_recipes` / `get_recipe` to see whether a template already fits. Read `image://design-guide` (this file) once, and read the JSON `warnings` after every render.

## 2. Art direction rules

**Themes** (used by `render_chart`, `render_recipe`, and `render_three` palettes):

| Theme | Mood | bg | ink | muted | line/grid | accent |
| --- | --- | --- | --- | --- | --- | --- |
| `paper` | Warm editorial paper | `#F4EFE6` | `#1B1813` | `#6D6558` | `#DDD3C3` | `#C2410C` |
| `editorial` | Gallery white, signal red | `#FAF7F1` | `#12110F` | `#6B6760` | `#E3DDD2` | `#D92D20` |
| `midnight` | Deep navy, coral accent | `#0C1016` | `#F1EEE7` | `#8D97A3` | `#232C37` | `#FF7A59` |
| `forest` | Deep green, gold accent | `#0E1F1A` | `#F0EFE6` | `#9DB3A8` | `#233B33` | `#E9C46A` |
| `cobalt` | Deep blue, amber accent | `#0E2A47` | `#F4F1EA` | `#9DB1C7` | `#1D3E60` | `#F2B441` |

Series palettes are returned by `list_recipes()` and defined in the theme list above; default order is accent first, then complementary colours. Prefer one theme per image and **one accent colour** for emphasis. Don't mix palettes.

**Bundled fonts** (available in every HTML/SVG/chart/recipe render via `font-family`, already @font-face loaded):

- `'Inter'` — body, UI, captions, labels. Weights 100–900.
- `'Space Grotesk'` — headlines, numbers, eyebrows, pills. Weights 300–700.
- `'Playfair Display'` — editorial serif quotes, titles. Weights 400–900, italic available.
- `'JetBrains Mono'` — code, labels, indices, footnotes. Weights 100–800.

Use `list_fonts()` for details. Always include a generic fallback (`sans-serif` / `serif`).

**Type scale** (relative to a 1080×1080 canvas, scale with `vw`/`vh` or `clamp()`):

- Eyebrow/label: 13–20 px, uppercase, `letter-spacing: .14em–.2em`, weight 600.
- Body: 18–26 px, line-height 1.5, colour `muted`.
- Card/feature title: 24–36 px, weight 600, line-height 1.15, tracking -0.02em.
- Display headline: 56–140 px, weight 600–700, line-height .98–1.1, tracking -0.03em to -0.045em.
- Hero metric: 90–230 px, weight 700, line-height .85, tracking -0.05em, tabular numerals.
- Never set body text below 14 px at 1080 px width. Use contrast ≥ 4.5:1 for body text (≥ 3:1 for large display text).

**Spacing & shape:** 4-8-12-16-24-32-48-64-96 scale; outer margins 6–9% of canvas; cards radius 18–24 px, pills 999 px; hairline borders 1–1.5 px in `line` colour; shadows subtle and rare. Align everything to a grid; keep one dominant focal element and generous negative space.

**Avoid AI slop:** no default purple/pink gradients, no glowing blobs, no glassmorphism everywhere, no emoji as icons (draw a clean inline SVG icon), no rainbow palettes, no filler text, no centred wall-of-text, no decorative clutter behind text, no tiny low-contrast labels, no drop-shadow on every element.

For HTML: work at the exact canvas size. Use `width:100vw; height:100vh; overflow:hidden` on a root wrapper, set the page background explicitly, and keep all CSS inline in a `<style>` block. The renderer automatically injects bundled fonts and resets `html, body` margins. External network requests are **blocked** by default (use inline SVG/data URIs, or pass `allow_external=True` when truly needed). Static renders disable CSS animations/transitions. Built-in assets you can reference: `/__assets__/echarts/echarts.min.js`, `/__assets__/three/three.module.js`, `/__assets__/three/addons/` (registered as `three/addons/` in the example import map below), and fonts via the injected stylesheet.

```html
<script type="importmap">
{"imports":{"three":"/__assets__/three/three.module.js","three/addons/":"/__assets__/three/addons/"}}
</script>
```

## 3. Tool contracts

### render_svg
`render_svg(svg, width=None, height=None, background="transparent", scale=2, format="png", output_path=None)`
Include a `viewBox` on the root `<svg>` (required for predictable scaling; if missing it is inferred from width/height). When `width`/`height` are omitted, the viewBox is fitted to a 1024 px longest side. Fonts are available by family name. Use `<text>` sparingly (HTML is better for wrapped text). With no text/foreignObject/style/image/filter/script, shapes-only SVG renders through resvg (~fast path); otherwise Chromium. `background="transparent"` yields alpha PNG.

### render_html
`render_html(html, width=1080, height=1080, scale=2, background="#ffffff", selector=None, full_page=False, wait_ms=0, wait_for=None, allow_external=False, format="png", output_path=None)`
`wait_for` accepts a CSS selector or `"js:<expression>"` (truthy predicate). `selector` screenshots only that element. `full_page=True` captures scrolling content. Output is PNG internally; `format` converts to `webp`/`jpeg`. Check `warnings` in the JSON report: clipped overflow, content outside the canvas, low-contrast text, broken images, console/page errors, blocked external requests.

### render_chart
`render_chart(spec, width=1200, height=720, scale=2, theme="paper", format="png", output_path=None)`

`spec` (JSON object):

```json
{
  "type": "bar | line | area | pie | donut | scatter | radar",
  "title": "Revenue by quarter", "subtitle": "2026, USD millions", "source": "Source: Finance",
  "labels": ["Q1", "Q2", "Q3", "Q4"],
  "series": [{"name": "Revenue", "values": [12.4, 15.1, 14.2, 19.8]}],
  "value_prefix": "$", "value_suffix": "M",
  "show_values": true, "legend": true, "theme": "paper"
}
```

- bar: `horizontal` (bool), `stacked` (bool) or per-series `"stack": "group"`; optional `min`/`max`; labels shown by default when ≤16 categories.
- line / area: `smooth` (bool), `stacked`, series colour via `"color"`; labels off by default (`show_values: true` enables).
- pie / donut: either `"data": [{"name":"A","value":10}, ...]` or `"labels"` + `series[0].values`. `show_labels` (default true), `legend` (default = not show_labels), donut centre total via `center_label` / `center_caption`.
- scatter: series `{"name":"Group", "points": [[x,y], ...], "symbol_size": 11}`, optional `x_label`, `y_label`.
- radar: `indicators` (list of names or `{name, max}`) + series `values`; legend automatic for multiple series.
- Value templates: `value_prefix`, `value_suffix` are applied to data labels and axis numbers.
- For a different spec, `theme` picks palette/background; explicit `background`, `ink`, `muted`, `grid`, `accent`, `palette` in the spec override the theme.

### render_recipe
`render_recipe(name, params=None, width=None, height=None, scale=2, format="png", output_path=None)`
Call `list_recipes()` for names/params, or `get_recipe(name)` to get the full HTML template and adapt it with `render_html`. Built-ins: `quote_card` (1080×1350), `stat_card` (1200×675), `announcement` (1080×1080), `slide_title` (1920×1080), `feature_cards` (1600×900). Use newlines in `headline`/`title` for line breaks.

### render_three
`render_three(scene_js, width=1280, height=720, scale=2, background="#0b0f14", seed=42, theme="midnight", format="png", output_path=None)`

`scene_js` is the body of an async function executed **once** with these arguments:

`THREE, scene, camera, renderer, W, H, SCALE, width, height, seed, rand, randRange, randInt, palette, PALETTE, colors, COLORS, keyLight, fillLight, hemiLight, envTexture`

The template already sets up a WebGL renderer (antialias, ACES tone mapping, sRGB, shadows, `preserveDrawingBuffer`), a PBR environment (`RoomEnvironment` + PMREM on `scene.environment`), a camera at `(4.2, 3.0, 6.2)` looking at the origin, and `keyLight` / `fillLight` / `hemiLight`. It renders once after your code finishes (no animation loop, use `rand()` for deterministic randomness). Return an object to customise the final render: `{ camera: myCamera }` to use an orthographic/custom camera, and/or `{ render: (renderer, scene, camera) => { /* e.g. composer.render() */ } }`.

```js
const geo = new THREE.TorusKnotGeometry(1.1, 0.34, 220, 32);
const mat = new THREE.MeshPhysicalMaterial({
  color: 0xff7a59, roughness: 0.22, metalness: 0.15, clearcoat: 1, clearcoatRoughness: 0.15
});
const knot = new THREE.Mesh(geo, mat);
knot.castShadow = true; knot.rotation.x = 0.5; knot.rotation.y = 0.8;
scene.add(knot);
const floor = new THREE.Mesh(
  new THREE.CircleGeometry(9, 64),
  new THREE.MeshStandardMaterial({ color: 0x11161d, roughness: 0.9 })
);
floor.rotation.x = -Math.PI / 2; floor.position.y = -1.7; floor.receiveShadow = true;
scene.add(floor);
camera.position.set(3.6, 2.4, 5.4); camera.lookAt(0, 0, 0);
```

Extra add-ons available for dynamic `await import(...)`: `three/addons/environments/RoomEnvironment.js`, `three/addons/geometries/RoundedBoxGeometry.js`. Keep geometry counts reasonable for software WebGL (SwiftShader): prefer medium segment counts, avoid multi-MB textures, test with `scale=1` first when iterating. Load external textures from data URLs only. The JSON report includes `three_info` (draw calls, triangles, objects, textures).

### render_three_animation
`render_three_animation(scene_js, frame_js, width=1280, height=720, duration=4.0, fps=30, scale=1, background="#0b0f14", seed=42, theme="midnight", output_format="mp4", output_path=None)`

Same `scene_js` contract runs once. `frame_js` runs for every frame (awaitable) with all scene args plus `t` (seconds), `frame` (index), `frames` (total), `progress` (0..1), `duration`. After `frame_js`, the template renders automatically. Output formats: `mp4`, `webm`, `gif`, `webp` (≤360 frames, ≤1920×1080 at scale 1). Returns a poster PNG as image content; the JSON report has `video_path` (encoded animation), `poster_path` / `path` (saved poster PNG), `frames`, `fps`, `duration_s` and `bytes`.

```js
// frame_js example (scene_js must expose the objects it animates on a global or closure variable)
// scene_js: globalThis.knot = knot;
globalThis.knot.rotation.y = t * 0.9;
globalThis.knot.rotation.x = 0.5 + Math.sin(t * 1.3) * 0.15;
```

### render_animation
`render_animation(html, frame_js, width=1280, height=720, duration=3.0, fps=30, output_format="mp4", scale=1, background="#0b0f14", allow_external=False, wait_ms=0, output_path=None)`
For plain HTML/CSS/Canvas/Three pages. `frame_js` runs each frame with `(t, frame, frames, width, height, progress, duration)`; update the DOM/canvas/styles, then Chromium screenshots the viewport. CSS animations are **not** frozen in this tool; drive motion explicitly with `t` for deterministic output. Same output formats/poster behaviour as above.

### render_python
`render_python(code, width=1200, height=800, scale=2, theme="paper", seed=42, timeout_s=30, format="png", output_path=None)`

Code runs in an isolated subprocess (`python -I`, memory/CPU/file limits, minimal env, no inherited secrets, timeout 1–120 s). Available pre-imported globals:

- `np` (numpy), `Image, ImageDraw, ImageFont, ImageFilter, ImageOps, ImageChops, ImageEnhance, ImageColor` (Pillow)
- `matplotlib` (Agg) and `plt`; `new_figure(figsize=None, **kwargs)` returns `(fig, ax)` already sized to the output
- Canvas sizes: `width`, `height` (logical), `SCALE`, `WIDTH`, `HEIGHT`, `W`, `H` (output pixels = logical × scale). Draw PIL images at `(WIDTH, HEIGHT)`.
- Design tokens: `BG`, `INK`, `MUTED`, `GRID`, `ACCENT`, `PALETTE` / `palette` (list), `theme` / `colors` (dict)
- Determinism: `SEED`, `rng = np.random.default_rng(SEED)`, `random = random.Random(SEED)`
- `save(obj)`: save a PIL image or matplotlib Figure to the output; if you do nothing, the runner falls back to `img` (PIL or Figure), `fig`, or the current matplotlib figure.

```python
# procedural "flow field" example
import math
im = Image.new("RGB", (WIDTH, HEIGHT), BG)
px = im.load()
for y in range(HEIGHT):
    for x in range(WIDTH):
        u, v = x / WIDTH, y / HEIGHT
        w = 0.5 + 0.5 * math.sin(9 * u + 4 * v + math.sin(7 * v) * 1.4)
        px[x, y] = (int(244 - 180 * w * u), int(239 - 120 * w * v), int(230 - 140 * w * (1 - u)))
draw = ImageDraw.Draw(im)
for i in range(46):
    x0 = rng.uniform(0, WIDTH); y0 = rng.uniform(0, HEIGHT)
    pts = [(x0, y0)]
    for _ in range(22):
        x0 += math.cos(y0 * 0.007 + i) * 18; y0 += math.sin(x0 * 0.006 - i) * 18
        pts.append((x0, y0))
    draw.line(pts, fill=INK, width=max(1, SCALE))
save(im)
```

For matplotlib charts, `fig, ax = new_figure()` then `save(fig)` (do not pass custom dpi/figsize unless you intentionally want a different pixel size). Matplotlib only has DejaVu fonts; use `render_chart` for premium chart typography.

### generate_image
`generate_image(prompt, width=1024, height=1024, format="png", output_path=None)`
Generates a photorealistic or studio-style image with an external model. Two backends, selected by `IMAGE_MCP_IMAGE_PROVIDER`:
- `openai` (default): any OpenAI-compatible `/images/generations` endpoint. Requires `IMAGE_MCP_IMAGE_API_KEY` (or `OPENAI_API_KEY`); optional `IMAGE_MCP_IMAGE_API_BASE` and `IMAGE_MCP_IMAGE_MODEL` (default `gpt-image-1`).
- `pollinations`: free, no API key. Uses the Pollinations prompt endpoint with `IMAGE_MCP_IMAGE_MODEL` (default `flux`; optional `IMAGE_MCP_IMAGE_SEED`). The free endpoint is rate-limited (HTTP 402/429; the client retries briefly), caps output around 0.6 MP and may add a small bottom-right watermark.

Write a detailed prompt: subject (specify "fictional adult" rather than a real person), framing (e.g. "head-and-shoulders, head centered, both shoulders visible, vertical 4:5"), wardrobe, background, lighting, lens (85mm f/2.8), and style. If neither backend is configured you'll get a clear error; fall back to programmatic tools for non-photoreal work, and you can crop a watermark strip afterwards with `render_python` or any image tool.

## 4. Output, formats, workflow

- Every render returns **image content** (so the user can see it immediately) + a **JSON text block**: `path`, dimensions, `render_ms`, `warnings`, `diagnostics` and engine info. The saved file always exists at `path`; relative `output_path` values resolve from the server's working directory.
- Formats: `png` (default), `webp`, `jpeg` for static tools; `mp4`, `webm`, `gif`, `webp` for animations.
- Canvas limits: logical 16–2048 px, scale 1–3, output capped at 4096 px per side. Animations: ≤360 frames, ≤1920 px logical side.
- Limits: keep text short and layouts generous; if the diagnostics report overflow, reduce font sizes / text length / padding instead of ignoring them. Fix low-contrast text (≥4.5:1 normal, ≥3:1 large), broken images, and blocked external URLs before finishing.
- Recommended loop: pick tool + theme → sketch layout → render → read `warnings` (and look at the returned image if you have vision) → refine once or twice → deliver the final `path`.
- For assets referenced from the user's brief, request them to be placed on disk and use `allow_external=True` only when a network asset is explicitly needed. Never put secrets in HTML/JS.

## 5. Quick decisions

- **"Make a diagram/flowchart"** → `render_svg` with a `viewBox`, rounded rects, 2 px strokes, Inter/Space Grotesk labels 16–22 px, arrow markers, theme palette. Avoid cramped nodes: at least 32 px padding, 24 px gaps.
- **"Make a social post"** → `render_recipe` if one matches, else `render_html` at 1080×1080 or 1080×1350 with a single headline, one supporting line, a clear CTA/footer and lots of space.
- **"Show this data"** → `render_chart` with a theme, a concise title/subtitle/source, `show_values` for ≤8 bars, no chartjunk.
- **"Make something 3D / a hero visual"** → `render_three` with PBR materials, ground plane + shadow, 2–4 objects, accent-colour hero object, deliberate camera angle, dark or paper background.
- **"Make a pattern/abstract/generative art"** → `render_python` (numpy/Pillow) or `render_html` + Canvas, seeded, theme colours.
- **"Animate it"** → `render_three_animation` for 3D loops (4–6 s, 30 fps, looping motion), `render_animation` for CSS/SVG/Canvas motion.
