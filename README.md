# MCP servers

A collection of Python MCP servers maintained in this repository.

| Folder | Package | What it does |
| --- | --- | --- |
| [`seleniumbase/`](seleniumbase/README.md) | `seleniumbase-mcp` | **Playwright MCP-compatible** browser automation over MCP, powered by SeleniumBase. Exposes the same 72 tools (snapshots with refs, forms, network, storage, tabs, PDF, vision, devtools). |
| [`browser/`](browser/README.md) | `browser-mcp` | SeleniumBase UC-mode browser API (navigation, elements, frames, cookies, network capture, Ghostwire helpers). |
| [`search/`](search/README.md) | `search-mcp` | Web search and page fetching with parallel/deep search helpers. |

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
