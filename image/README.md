# image-mcp

Programmatic image & animation generation MCP server for models that cannot generate images natively. A text-only LLM writes SVG, HTML/CSS, ECharts specs, Three.js scenes or Python; `image-mcp` renders them to polished PNG/WebP/JPEG (and MP4/WebM/GIF/WebP animations) with a warm headless Chromium, bundled fonts and curated themes, saves the result to disk and returns it as MCP image content plus a JSON report.

| Folder | Package | What it does |
| --- | --- | --- |
| [`image/`](.) | `image-mcp` | **Programmatic visual generation** over MCP: SVG (resvg fast path), HTML/CSS, ECharts charts, Three.js r187 (static + animation), HTML animations, isolated Python (numpy/Pillow/matplotlib), parameterised recipes, bundled fonts, text diagnostics and an optional photorealistic API hook. |

## Features

- **SVG** — `render_svg`: crisp vector output; shapes-only SVGs go through resvg (milliseconds), text/filters/foreignObject through Chromium.
- **HTML/CSS** — `render_html`: posters, cards, UI mockups, infographics, typographic layouts. 2x device scale factor, deterministic static captures, selector/full-page capture.
- **Charts** — `render_chart`: bar, line, area, pie, donut, scatter and radar charts from a declarative JSON spec, rendered as SVG with ECharts 6.
- **Recipes** — `render_recipe` / `list_recipes` / `get_recipe`: five designed templates (`quote_card`, `stat_card`, `announcement`, `slide_title`, `feature_cards`) plus their editable HTML source.
- **3D** — `render_three`: Three.js r187 WebGL scenes with ACES tone mapping, soft shadows, PMREM `RoomEnvironment` and seeded randomness. `render_three_animation` exports deterministic MP4/WebM/GIF/WebP clips.
- **Animation** — `render_animation`: frame-by-frame HTML/CSS/Canvas/JS → MP4/WebM/GIF/WebP + poster frame.
- **Python** — `render_python`: numpy, Pillow and matplotlib in an isolated subprocess with CPU/memory/time limits, minimal environment and seeded randomness (fractals, noise, flow fields, data art).
- **Design system built in** — Inter, Space Grotesk, Playfair Display and JetBrains Mono (variable, latin + latin-ext including Turkish glyphs), five curated themes (`paper`, `editorial`, `midnight`, `forest`, `cobalt`), and `get_design_guide` with typography, spacing and anti-slop rules.
- **Text diagnostics** — every render reports clipped overflow, content outside the canvas, low-contrast text (WCAG ratios), broken images, console/JS errors, blocked external requests, loaded fonts and Three.js render stats, so text-only models can iterate without seeing the image.
- **Photorealistic generation** — `generate_image` tool with two backends: any OpenAI-compatible `/images/generations` API when `IMAGE_MCP_IMAGE_API_KEY` is set (`IMAGE_MCP_IMAGE_PROVIDER=openai`, default), or the **free, keyless Pollinations backend** (`IMAGE_MCP_IMAGE_PROVIDER=pollinations`; output may be capped near 0.6 MP and include a small watermark).

## Install

```bash
cd image
python3 -m venv .venv && source .venv/bin/activate
pip install -e .
playwright install chromium        # skip if Playwright's Chromium is already installed
```

Requirements: Python ≥ 3.10. `ffmpeg` is optional for video (the `imageio-ffmpeg` dependency bundles a binary; GIF/WebP use Pillow).

## OpenCode / MCP client configuration

Add to `~/.config/opencode/opencode.json` (or use the provided [`opencode.json`](opencode.json) in a project):

```json
{
  "mcp": {
    "image": {
      "type": "local",
      "command": ["/absolute/path/to/image/.venv/bin/image-mcp"],
      "enabled": true
    }
  }
}
```

Or run from source without installing the entry point:

```json
{
  "mcp": {
    "image": {
      "type": "local",
      "command": ["python3", "-m", "image_mcp.server"],
      "environment": { "PYTHONPATH": "/absolute/path/to/image/src" },
      "enabled": true
    }
  }
}
```

Standard `.mcp.json` format is also included. Restart the client after adding the server.

### Environment variables

| Variable | Default | Purpose |
| --- | --- | --- |
| `IMAGE_MCP_OUTPUT_DIR` | `~/.image-mcp/outputs` | Where renders are auto-saved when no `output_path` is passed. |
| `IMAGE_MCP_CONCURRENCY` | `3` | Max simultaneous Chromium pages. |
| `IMAGE_MCP_CHROME` | auto | Chrome/Chromium executable path if Playwright's browser is unavailable (`channel: chromium` and system Chrome are tried as fallbacks). |
| `IMAGE_MCP_IMAGE_PROVIDER` | `openai` | Image backend for `generate_image`: `openai` (OpenAI-compatible API, needs a key) or `pollinations` (free, no key, rate-limited, ~0.6 MP + possible watermark). |
| `IMAGE_MCP_IMAGE_API_KEY` (or `OPENAI_API_KEY`) | — | Enables the `openai` backend (OpenAI-compatible `/images/generations`). |
| `IMAGE_MCP_IMAGE_API_BASE` | `https://api.openai.com/v1` | Base URL for the `openai` image API. |
| `IMAGE_MCP_IMAGE_MODEL` | `gpt-image-1` (`openai`) / `flux` (`pollinations`) | Model name for `generate_image`. |
| `IMAGE_MCP_IMAGE_SEED` | — | Optional fixed seed for the Pollinations backend. |

## Tools

| Tool | Output | Purpose |
| --- | --- | --- |
| `render_svg` | PNG/WebP/JPEG | SVG markup → raster. `viewBox` recommended; transparent backgrounds supported. |
| `render_html` | PNG/WebP/JPEG | HTML/CSS/SVG/Canvas document → image. Supports `selector`, `full_page`, `wait_for` (selector or `js:`), `allow_external`. |
| `render_chart` | PNG/WebP/JPEG | Declarative chart spec → ECharts SVG → image. |
| `render_recipe` | PNG/WebP/JPEG | Designed template + params → image. |
| `render_three` | PNG/WebP/JPEG | Three.js scene JS → WebGL image. |
| `render_three_animation` | MP4/WebM/GIF/WebP (+ poster PNG) | Three.js setup + per-frame JS → video. |
| `render_animation` | MP4/WebM/GIF/WebP (+ poster PNG) | HTML document + per-frame JS → video. |
| `render_python` | PNG/WebP/JPEG | Isolated numpy/Pillow/matplotlib script → image. |
| `generate_image` | PNG/WebP/JPEG | Photorealistic / studio-style generation via an OpenAI-compatible API or the free Pollinations backend. |
| `list_recipes`, `get_recipe` | JSON | Discover recipes / fetch editable HTML templates. |
| `list_fonts` | JSON | Bundled font families, roles, weights, themes. |
| `get_design_guide` | Markdown | Full design system + tool contracts + examples. |

Resources: `image://design-guide`, `image://recipes/{name}`. Prompt: `visual_brief`.

Every render tool returns **image content** (base64 PNG/WebP/JPEG or a poster frame) followed by a **JSON text block**:

```json
{
  "path": "/root/.image-mcp/outputs/chart-20261216-004512-a1b2.png",
  "width": 2400,
  "height": 1440,
  "format": "png",
  "bytes": 184320,
  "render_ms": 412,
  "engine": "echarts",
  "logical_width": 1200,
  "logical_height": 720,
  "scale": 2,
  "warnings": [],
  "diagnostics": {
    "page": { "scrollWidth": 1200, "scrollHeight": 720, "scrollsHorizontally": false, "scrollsVertically": false },
    "overflow": [], "offscreen": [], "low_contrast": [], "broken_images": [],
    "fonts_loaded": ["Inter 400", "..."], "console_errors": [], "page_errors": [],
    "blocked_requests": [], "failed_requests": [], "http_errors": []
  }
}
```

## Quick examples

### Chart

```json
{
  "type": "bar",
  "title": "Quarterly revenue",
  "subtitle": "2026 · USD millions",
  "labels": ["Q1", "Q2", "Q3", "Q4"],
  "series": [{ "name": "Revenue", "values": [12.4, 15.1, 14.2, 19.8] }],
  "value_prefix": "$", "value_suffix": "M",
  "source": "Source: Finance"
}
```

### Three.js scene

```js
const geo = new THREE.TorusKnotGeometry(1.1, 0.34, 220, 32);
const mat = new THREE.MeshPhysicalMaterial({
  color: 0xff7a59, roughness: 0.22, metalness: 0.15, clearcoat: 1, clearcoatRoughness: 0.15
});
const knot = new THREE.Mesh(geo, mat);
knot.castShadow = true; knot.rotation.set(0.5, 0.8, 0);
scene.add(knot);

const floor = new THREE.Mesh(
  new THREE.CircleGeometry(9, 64),
  new THREE.MeshStandardMaterial({ color: 0x11161d, roughness: 0.9 })
);
floor.rotation.x = -Math.PI / 2; floor.position.y = -1.7; floor.receiveShadow = true;
scene.add(floor);

camera.position.set(3.6, 2.4, 5.4); camera.lookAt(0, 0, 0);
```

Available scene arguments: `THREE, scene, camera, renderer, W, H, SCALE, width, height, seed, rand, randRange, randInt, palette, PALETTE, colors, COLORS, keyLight, fillLight, hemiLight, envTexture`. Return `{ camera }` and/or `{ render(renderer, scene, camera) }` to customise the final frame.

### Python (procedural)

```python
im = Image.new("RGB", (WIDTH, HEIGHT), BG)
d = ImageDraw.Draw(im)
for i in range(60):
    x, y = rng.uniform(0, WIDTH), rng.uniform(0, HEIGHT)
    r = rng.uniform(40, 220) * SCALE
    d.ellipse([x - r, y - r, x + r, y + r], outline=PALETTE[i % len(PALETTE)], width=2 * SCALE)
save(im)
```

See `get_design_guide` for the complete contract of every tool (chart spec fields, animation frame args, fonts, themes, spacing, anti-slop rules, review workflow).

## Architecture

```
MCP client (OpenCode, Claude Desktop, ...)
        │  stdio (FastMCP)
        ▼
image-mcp
  ├─ SVG  ──► resvg-py fast path (shapes-only) ──► Chromium fallback
  ├─ HTML / charts / recipes / Three.js ──► warm Chromium pool (Playwright)
  │        local origin https://image-mcp.local serves page + bundled assets
  │        external requests blocked unless allow_external=True
  ├─ Python ──► isolated subprocess (python -I, rlimits, minimal env, timeout)
  ├─ Animation ──► Chromium frames ──► ffmpeg (MP4/WebM) or Pillow (GIF/WebP)
  └─ External photorealistic API (optional, env-configured)
```

## Limits & security notes

- Static canvases: logical size 16–2048 px (charts/recipes/three have their own minimums), `scale` 1–3, output capped at 4096 px per side. Animations: ≤ 360 frames, ≤ 1920 px logical side, scale 1–2.
- `render_html`, `render_three` and animations execute arbitrary JS/shaders inside headless Chromium; `render_python` executes arbitrary Python in a limited subprocess (CPU/memory/file-size rlimits, minimal environment without inherited secrets, timeout, isolated mode). Treat this server as a local developer tool, like a browser automation MCP.
- External network access from rendered pages is blocked by default and reported in diagnostics.
- Software WebGL (SwiftShader) is enabled for headless Three.js; complex scenes may take seconds. Use `scale=1` while iterating.
- Bundled fonts support Latin + Latin Extended (Turkish etc.); CJK/Arabic text falls back to system fonts if present.

## Files

```
image/
├── src/image_mcp/
│   ├── server.py          # FastMCP tools, resources, prompt, entry point
│   ├── browser.py         # warm Chromium pool, asset routing, diagnostics JS
│   ├── svg_tools.py       # SVG normalisation + resvg/Chromium rendering
│   ├── charts.py          # chart spec → ECharts option + HTML
│   ├── recipes.py         # recipe metadata + template filling
│   ├── three_tools.py     # Three.js scene/animation templates
│   ├── animations.py      # generic HTML animation renderer
│   ├── video.py           # ffmpeg / Pillow encoding
│   ├── python_runner.py   # isolated Python subprocess runner
│   ├── external.py        # optional OpenAI-compatible image API
│   ├── themes.py          # shared themes & palettes
│   └── assets/            # fonts, Three.js, ECharts, recipe templates, design guide
├── pyproject.toml
├── opencode.json / .mcp.json
├── tests/smoke_test.py    # end-to-end MCP client smoke test
└── THIRD_PARTY_NOTICES.md
```

## Tests

```bash
cd image
.venv/bin/python tests/smoke_test.py
```

The smoke test launches the real MCP server over stdio, lists tools, calls every render tool and asserts that image/video files are produced.

## License

MIT (server code). Bundled third-party assets keep their own licenses — see [`THIRD_PARTY_NOTICES.md`](THIRD_PARTY_NOTICES.md).
