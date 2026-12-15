# MCP servers

A collection of Python MCP servers maintained in this repository.

| Folder | Package | What it does |
| --- | --- | --- |
| [`seleniumbase/`](seleniumbase/README.md) | `seleniumbase-mcp` | **Playwright MCP-compatible** browser automation over MCP, powered by SeleniumBase. Exposes the same 72 tools (snapshots with refs, forms, network, storage, tabs, PDF, vision, devtools). |
| [`browser/`](browser/README.md) | `browser-mcp` | SeleniumBase UC-mode browser API (navigation, elements, frames, cookies, network capture, Ghostwire helpers). |
| [`search/`](search/README.md) | `search-mcp` | Web search and page fetching with parallel/deep search helpers. |
| [`image/`](image/README.md) | `image-mcp` | **Programmatic image & animation generation**: SVG, HTML/CSS, ECharts charts, Three.js 3D (static + video), HTML animations, isolated Python (numpy/Pillow/matplotlib), designed recipes, bundled fonts, text diagnostics and an optional photorealistic API hook. |

## Quick start: Playwright MCP replacement

```bash
cd seleniumbase
python3 -m venv .venv && source .venv/bin/activate
pip install -e ".[video,dev]"
seleniumbase-mcp --headless
```

MCP client config:

```json
{
  "mcpServers": {
    "seleniumbase": {
      "command": "seleniumbase-mcp",
      "args": ["--headless"]
    }
  }
}
```

See [`seleniumbase/README.md`](seleniumbase/README.md) for all tools, options and
the parity/limitations table.

## Quick start: image generation MCP

```bash
cd image
python3 -m venv .venv && source .venv/bin/activate
pip install -e .
playwright install chromium
image-mcp
```

MCP client config:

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

See [`image/README.md`](image/README.md) for tools (SVG, HTML, charts, Three.js,
recipes, Python, animations), the design guide, bundled fonts/themes and
diagnostics.
