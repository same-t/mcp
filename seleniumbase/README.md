# SeleniumBase MCP

A Model Context Protocol (MCP) server that drives a real browser through
[SeleniumBase](https://github.com/seleniumbase/SeleniumBase) and exposes the
**same 72-tool surface as [Playwright MCP](https://github.com/microsoft/playwright-mcp)**.

It is a drop-in replacement for Playwright MCP in OpenCode, Claude Code,
Claude Desktop, Cursor, VS Code, Windsurf, Codex, Gemini CLI and any other MCP
client. Tool names, parameters and capability names are kept identical, while
the automation engine underneath is SeleniumBase instead of Playwright.

```text
LLM / MCP client  ──stdio or HTTP──▶  seleniumbase-mcp
                                          │  SeleniumBase (Selenium + CDP)
                                          ▼
                                     Chrome / Edge / Firefox / Safari
```

## Why SeleniumBase?

- **UC mode by default** – Chrome/Chromium launches through SeleniumBase's
  undetected-chromedriver mode (`uc=True`), which is much better against bot
  detection. Disable it with `--no-uc` when you need plain WebDriver.
- **One Python dependency stack** – no Node.js runtime required for the browser
  server.
- **Rich high-level helpers** – downloads, waits, frames, tabs and JS helpers are
  already part of SeleniumBase; this project adds the MCP/ARIA layer on top.
- **Same agent workflow** – snapshots with stable element refs, not screenshots.

## Feature parity

| Area | Playwright MCP | seleniumbase-mcp |
| --- | --- | --- |
| Tool names / input schemas | ✅ | ✅ 1:1 for all 72 exposed tools |
| ARIA snapshot with `eN` refs | ✅ | ✅ injected accessibility tree |
| Click / type / form / select / drag / drop | ✅ | ✅ |
| Console & network inspection | ✅ | ✅ injected capture + CDP status |
| Request mocking (`browser_route`) | ✅ | ✅ fetch + XHR interception |
| Cookies / localStorage / sessionStorage / storage state | ✅ | ✅ |
| Tabs & isolated contexts | ✅ | ✅ (isolated context = separate browser) |
| Screenshots, full-page, element, WebP | ✅ | ✅ |
| PDF | ✅ | ✅ (Chromium) |
| Coordinate mouse tools | ✅ | ✅ (CDP; Actions fallback) |
| Highlight, annotation, recording, tracing, video | ✅ | ✅ (see limitations) |
| Code generation | TypeScript/JS | SeleniumBase **Python** |
| Playwright trace `.zip` | ✅ | ❌ JSON action/network/console trace |

Capabilities `storage`, `network`, `testing`, `devtools`, `vision`, `pdf` and
`config` are **enabled by default** so the complete Playwright MCP surface is
available out of the box. Restrict them with `--caps` if you want a smaller
tool list.

## Install

```bash
git clone https://github.com/same-t/mcp.git
cd mcp/seleniumbase

python3 -m venv .venv
source .venv/bin/activate
pip install -e ".[video,dev]"
```

`[video]` pulls `imageio-ffmpeg` for WebM video output. Without it (or a system
`ffmpeg`), `browser_start_video` writes an animated GIF instead.

SeleniumBase downloads a matching chromedriver automatically. Install Chrome,
Chromium, Edge or Firefox first. On a server without a display, pass
`--headless`. A custom browser binary can be selected with
`--executable-path /path/to/chrome`.

## Run

```bash
# stdio (normal MCP client usage)
seleniumbase-mcp --headless

# without installing
PYTHONPATH=src python3 -m seleniumbase_mcp.server --headless

# Streamable HTTP on http://127.0.0.1:8931/mcp
seleniumbase-mcp --headless --port 8931 --host 127.0.0.1
```

## Client configuration

### OpenCode

```json
{
  "$schema": "https://opencode.ai/config.json",
  "mcp": {
    "seleniumbase": {
      "type": "local",
      "command": ["seleniumbase-mcp", "--headless"],
      "enabled": true
    }
  }
}
```

### Claude Code

```bash
claude mcp add seleniumbase -- seleniumbase-mcp --headless
```

### Claude Desktop / Cursor / VS Code / Windsurf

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

If you run from a checkout without installing:

```json
{
  "mcpServers": {
    "seleniumbase": {
      "command": "python3",
      "args": ["-m", "seleniumbase_mcp.server", "--headless"],
      "env": { "PYTHONPATH": "/absolute/path/to/mcp/seleniumbase/src" }
    }
  }
}
```

Bundled examples: [`.mcp.json`](.mcp.json) and [`opencode.json`](opencode.json).

## Configuration

CLI flags mirror Playwright MCP where possible. Every flag also has an
environment variable, with both `SELENIUMBASE_MCP_*` and `PLAYWRIGHT_MCP_*`
prefixes accepted (so existing Playwright MCP configs can simply swap the
command).

| Flag | Environment | Default | Description |
| --- | --- | --- | --- |
| `--browser` | `*_BROWSER` | `chrome` | `chrome`, `chromium`, `edge`, `firefox`, `safari` |
| `--headless` | `*_HEADLESS` | off | Run without a window |
| `--uc` / `--no-uc` | `*_UC` | **on** | SeleniumBase UC (undetected-chromedriver) mode for Chrome/Chromium |
| `--executable-path` | `*_EXECUTABLE_PATH` | auto | Browser binary |
| `--user-data-dir` | `*_USER_DATA_DIR` | per-workspace cache | Persistent profile |
| `--isolated` | `*_ISOLATED` | off | In-memory/temporary profile |
| `--viewport-size` | `*_VIEWPORT_SIZE` | `1280x720` | `WIDTHxHEIGHT` |
| `--device` | `*_DEVICE` | – | e.g. `iPhone 15`, `Pixel 7` |
| `--mobile` | `*_MOBILE` | off | Generic mobile emulation |
| `--user-agent` | `*_USER_AGENT` | browser | Custom UA |
| `--locale` | `*_LOCALE` | browser | Locale code |
| `--proxy-server` | `*_PROXY_SERVER` | – | `http://host:port` |
| `--proxy-bypass` | `*_PROXY_BYPASS` | – | Comma-separated hosts |
| `--ignore-https-errors` | `*_IGNORE_HTTPS_ERRORS` | off | Accept invalid certificates |
| `--timeout-action` | `*_TIMEOUT_ACTION` | `5000` | Action timeout (ms) |
| `--timeout-navigation` | `*_TIMEOUT_NAVIGATION` | `60000` | Navigation timeout (ms) |
| `--timeout-settle` | `*_TIMEOUT_SETTLE` | `500` | Post-action settle (ms) |
| `--idle-timeout` | `*_IDLE_TIMEOUT` | `3600000` headless / `0` headed | Close idle browser (ms) |
| `--console-level` | `*_CONSOLE_LEVEL` | `info` | `error`, `warning`, `info`, `debug` |
| `--output-dir` | `*_OUTPUT_DIR` | temp | Auto-named output files |
| `--file-paths` | `*_FILE_PATHS` | `relative` | `relative` or `absolute` |
| `--image-responses` | `*_IMAGE_RESPONSES` | `allow` | `allow`, `omit`, `only` |
| `--snapshot-mode` | `*_SNAPSHOT_MODE` | `full` | `full` or `none` |
| `--snapshot-boxes` | `*_SNAPSHOT_BOXES` | off | Add bounding boxes to snapshots |
| `--allow-unrestricted-file-access` | `*_ALLOW_UNRESTRICTED_FILE_ACCESS` | off | Allow paths outside workspace |
| `--save-session` | `*_SAVE_SESSION` | off | Save storage state on close |
| `--caps` | `*_CAPS` | all standard | Comma-separated capabilities |
| `--port` / `--host` | `*_PORT` / `*_HOST` | stdio | HTTP transport |
| `--storage-state` | `*_STORAGE_STATE` | – | Initial cookies/localStorage JSON |
| `--secrets` | `*_SECRETS_FILE` | – | dotenv file redacted from responses |
| `--redact-url-params` | `*_REDACT_URL_PARAMS` | – | Query params to redact |
| `--test-id-attribute` | `*_TEST_ID_ATTRIBUTE` | `data-testid` | Test-id attribute |
| `--workspace` | `*_WORKSPACE` | cwd | Workspace root for paths |
| `--config` | `*_CONFIG` | – | JSON config file |

### JSON config file

```json
{
  "browser": {
    "browserName": "chrome",
    "uc": true,
    "isolated": true,
    "launchOptions": { "headless": true },
    "contextOptions": { "viewport": { "width": 1280, "height": 720 } }
  },
  "capabilities": ["core", "vision", "pdf", "devtools", "network", "storage", "testing", "config"],
  "timeouts": { "action": 5000, "navigation": 60000, "settle": 500 },
  "console": { "level": "info" },
  "snapshot": { "mode": "full", "boxes": false },
  "imageResponses": "allow",
  "outputDir": "./.mcp-output"
}
```

## Tools (72)

All tool names match Playwright MCP. `target` accepts an ARIA ref (`e12`), a CSS
selector (`#submit`, `.card > a`), an XPath (`//button[1]`) or a text selector
(`Submit`). Action tools return the updated page URL, title and ARIA snapshot.

### Core automation (24)

| Tool | Purpose |
| --- | --- |
| `browser_navigate` | Open a URL |
| `browser_navigate_back` | Go back in history |
| `browser_click` | Click, double-click, right/middle click, modifier keys |
| `browser_type` | Fill an editable element; optional submit/slow typing |
| `browser_press_key` | Press a key or combo (`Control+A`) |
| `browser_hover` | Hover an element |
| `browser_drag` | Drag from one element to another |
| `browser_drop` | Drop files or MIME data onto an element |
| `browser_select_option` | Select one or more dropdown values |
| `browser_fill_form` | Fill text/checkbox/radio/combobox/slider fields |
| `browser_file_upload` | Upload one or more files |
| `browser_handle_dialog` | Accept/dismiss alert, confirm, prompt |
| `browser_wait_for` | Wait for text/time |
| `browser_snapshot` | ARIA snapshot with refs (subtree/depth/boxes) |
| `browser_find` | Search the snapshot by text or regex |
| `browser_take_screenshot` | Viewport, full-page or element PNG/JPEG/WebP |
| `browser_evaluate` | Run JS on the page or an element |
| `browser_run_code_unsafe` | Run SeleniumBase Python (see security) |
| `browser_resize` | Resize the viewport |
| `browser_emulate_media` | Color scheme, reduced motion, forced colors, print |
| `browser_console_messages` | Console log with severity filter |
| `browser_network_requests` | Numbered request list |
| `browser_network_request` | Headers/body of one request |
| `browser_close` | Close the browser |

### Tabs (1)

`browser_tabs` – `list`, `new`, `close`, `select`; optional isolated context.

### Network (4, `--caps=network`)

`browser_route`, `browser_route_list`, `browser_unroute`, `browser_network_state_set`.

### Storage (17, `--caps=storage`)

`browser_cookie_{list,get,set,delete,clear}`,
`browser_localstorage_{list,get,set,delete,clear}`,
`browser_sessionstorage_{list,get,set,delete,clear}`,
`browser_storage_state`, `browser_set_storage_state`.

### DevTools (13, `--caps=devtools`)

`browser_highlight`, `browser_hide_highlight`, `browser_annotate`,
`browser_resume`, `browser_start_recording`, `browser_stop_recording`,
`browser_start_tracing`, `browser_stop_tracing`,
`browser_start_video`, `browser_stop_video`, `browser_video_chapter`,
`browser_video_show_actions`, `browser_video_hide_actions`.

### Vision / coordinates (6, `--caps=vision`)

`browser_mouse_move_xy`, `browser_mouse_click_xy`, `browser_mouse_down`,
`browser_mouse_up`, `browser_mouse_drag_xy`, `browser_mouse_wheel`.

### PDF (1, `--caps=pdf`)

`browser_pdf_save` – Chromium only.

### Test assertions (5, `--caps=testing`)

`browser_generate_locator`, `browser_verify_element_visible`,
`browser_verify_text_visible`, `browser_verify_list_visible`,
`browser_verify_value`.

### Config (1, `--caps=config`)

`browser_get_config` – resolved configuration with secrets redacted.

### Extra opt-in tools (`--caps=skills`)

Playwright MCP ships these as internal "skill only" tools and does not expose
them over MCP. They are implemented here and can be enabled explicitly:

`browser_navigate_forward`, `browser_reload`, `browser_check`,
`browser_uncheck`, `browser_press_sequentially`, `browser_keydown`,
`browser_keyup`, `browser_console_clear`, `browser_network_clear`,
`browser_webmcp_list`, `browser_webmcp_call`.

## Snapshots and refs

`browser_snapshot` injects a script that walks the DOM (including open shadow
roots and same-origin iframes), computes ARIA roles, accessible names, values
and states, and assigns a stable `data-sb-mcp-ref` attribute:

```yaml
- generic [ref=e1]:
  - heading "Example Domain" [level=1] [ref=e2]
  - link "More information..." [ref=e3]:
    /url: https://iana.org/help/example-domains
  - textbox "Email" [ref=e4]: user@example.com
  - checkbox "Remember me" [checked] [ref=e5]
```

Pass `e4` as `target`. Refs survive re-snapshots but are invalidated by
navigation; call `browser_snapshot` again after the page changes.

## Notes and limitations

- **UC mode is the default for Chrome/Chromium.** It uses SeleniumBase
  undetected-chromedriver (`uc=True`), which is slower to start (~3–6 s) but
  much harder to detect. Use `--no-uc` for plain chromedriver, or when a
  specific CDP feature misbehaves. Edge/Firefox/Safari always run in normal
  mode. If UC + `--headless` fails on your OS, try `--no-uc`, or run headed
  with Xvfb.
- **`browser_run_code_unsafe` is Python, not Playwright JS.** It runs against
  `page` (a small Playwright-like facade), `sb` (SeleniumBase) and `driver`.
  Use `browser_evaluate` for JavaScript. Like the Playwright tool, it is
  RCE-equivalent and should only be enabled for trusted clients.
- **Tracing** produces a JSON event log (actions, console, network), not a
  Playwright `.zip` trace.
- **Video** is WebM when ffmpeg is available, otherwise an animated GIF.
- **Network mocking** intercepts `fetch` and `XMLHttpRequest`. It does not
  intercept top-level navigation or WebSocket traffic.
- **Request/response bodies** are captured for fetch/XHR up to 200 KB. Static
  resources come from the Performance API and have no bodies.
- **Cross-origin iframes** are not traversed; same-origin iframes are included in
  snapshots.
- **Isolated contexts** launch a separate browser instance (separate profile),
  because Selenium WebDriver cannot create multiple browser contexts inside one
  Chrome process.
- **Dialogs** block page scripts. Call `browser_handle_dialog` when the page
  state reports an open dialog; other page-script tools intentionally refuse to
  run until it is handled.
- **CDP-only features** (PDF, precise coordinate mouse, offline emulation,
  media emulation, file drops) need Chrome/Edge. Firefox/Safari fall back where
  possible.
- **Concurrent clients** cannot share the same persistent profile. Use
  `--isolated` or a distinct `--user-data-dir` per client, as with Playwright MCP.

## Security

This server is **not a security boundary**. It can navigate anywhere, read
cookies and execute arbitrary Python through `browser_run_code_unsafe`. Run it
with the same trust level as a local automation script. `--secrets` and
`--redact-url-params` are convenience redactions, not a security feature. The
workspace path guard is a guardrail against accidental file access, not a
sandbox.

## Development

```bash
pip install -e ".[dev]"
pytest -q                     # fast unit tests, no browser
SELENIUMBASE_MCP_LIVE=1 \
SELENIUMBASE_MCP_CHROME=/path/to/chrome \
pytest -q                     # adds live browser tests
```

The live tests start a local HTTP server and exercise navigation, snapshots,
refs, clicking, forms, storage and screenshots.

```
src/seleniumbase_mcp/
  config.py        CLI/env/JSON configuration
  session.py       SeleniumBase lifecycle, actions, CDP, storage, network
  jsbridge.py      injected ARIA snapshot/network/console/overlay JS
  snapshot.py      snapshot search and page-state formatting
  registry.py      tool registration, caps, errors, redaction
  video.py         screenshot frame recorder (WebM/GIF)
  tools/           core, tabs, network, storage, devtools, vision, pdf, testing
```

## License

MIT – see [LICENSE](LICENSE).

---

## Türkçe hızlı başlangıç

```bash
git clone https://github.com/same-t/mcp.git
cd mcp/seleniumbase
python3 -m venv .venv && source .venv/bin/activate
pip install -e ".[video,dev]"

# OpenCode / Claude / Cursor MCP ayarı:
# command: seleniumbase-mcp
# args:    ["--headless"]
seleniumbase-mcp --headless
```

Chrome/Chromium varsayılan olarak **UC modunda** (`uc=True`,
undetected-chromedriver) açılır; bot korumasına karşı daha iyidir, açılışı biraz
yavaştır. Gerekirse `--no-uc` ile normal moda dönün. Edge/Firefox/Safari normal
modda çalışır.

Playwright MCP'deki 72 aracın tamamı aynı isim ve parametrelerle çalışır.
`browser_snapshot` çağırıp `e12` gibi ref'leri `target` olarak kullanın.
Chrome/Edge dışındaki tarayıcılarda PDF, hassas fare koordinatları ve dosya
sürükle-bırak gibi CDP gerektiren özellikler sınırlıdır. `browser_run_code_unsafe`
Playwright JavaScript'i değil, SeleniumBase **Python** kodu çalıştırır.
