"""SeleniumBase MCP server entry point."""

from __future__ import annotations

import sys

from mcp.server.fastmcp import FastMCP

from .config import Config, load_config
from .registry import Registry
from .session import BrowserSession
from .tools import register_all

INSTRUCTIONS = """\
This server drives a real browser through SeleniumBase and exposes the same
tool surface as Playwright MCP.

Workflow:
1. Call browser_snapshot to inspect the page. Elements have stable refs such as
   `e12`; pass the ref as `target` to click/type/select/hover tools. CSS or
   XPath selectors are also accepted (`#submit`, `css=.card > a`, `xpath=//a`).
2. Prefer snapshots over screenshots for deciding what to do.
3. Refs are invalidated by navigation. Call browser_snapshot again after a page
   change instead of reusing stale refs.
4. If a JS dialog is open, page snapshots stop until browser_handle_dialog is
   called with accept=true/false.
5. Action tools return the updated page state and snapshot automatically.

Notes:
- Chrome starts in SeleniumBase UC (undetected-chromedriver) mode by default.
  Disable it with `--no-uc` if a site or CDP feature behaves badly in UC mode.
  Edge/Firefox/Safari always use normal WebDriver mode.
- `browser_run_code_unsafe` executes Python against `page`, `sb` and `driver`
  (SeleniumBase), not Playwright JavaScript. Use browser_evaluate for JS.
- Video is encoded as WebM when ffmpeg is available and as an animated GIF
  otherwise.
- Network mocking intercepts fetch/XHR and uses CDP when available.
"""


def create_server(cfg: Config | None = None) -> tuple[FastMCP, BrowserSession, Config]:
    cfg = cfg or load_config()
    mcp = FastMCP("seleniumbase-mcp", instructions=INSTRUCTIONS)
    session = BrowserSession(cfg)
    registry = Registry(mcp, cfg, session)
    register_all(registry)
    # Handy for tests and embedders.
    mcp.sb_session = session  # type: ignore[attr-defined]
    mcp.sb_config = cfg  # type: ignore[attr-defined]
    mcp.sb_registry = registry  # type: ignore[attr-defined]
    return mcp, session, cfg


def main(argv: list[str] | None = None) -> None:
    cfg = load_config(argv if argv is not None else sys.argv[1:])
    mcp, session, cfg = create_server(cfg)
    try:
        if cfg.port:
            mcp.settings.host = cfg.host
            mcp.settings.port = cfg.port
            mcp.run(transport="streamable-http")
        else:
            mcp.run(transport="stdio")
    finally:
        session.close()


if __name__ == "__main__":  # pragma: no cover
    main()
