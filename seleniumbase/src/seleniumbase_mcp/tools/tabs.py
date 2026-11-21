from __future__ import annotations

from typing import Literal

from mcp.server.fastmcp.exceptions import ToolError


def register(reg) -> None:
    tool = reg.tool
    s = reg.session

    @tool("browser_tabs", title="Manage tabs")
    def browser_tabs(
        action: Literal["list", "new", "close", "select"],
        index: float | None = None,
        url: str | None = None,
        isolatedContext: str | None = None,
    ) -> str:
        """List, create, close, or select a browser tab."""
        if action == "list":
            tabs = s.tab_info()
            if not tabs:
                return "No tabs are open."
            lines = ["### Open tabs"]
            for number, tab in enumerate(tabs):
                marker = "(current) " if tab.get("current") else ""
                lines.append(f"- {number}: {marker}[{tab.get('title', '')}]({tab.get('url', '')})")
            return "\n".join(lines)
        if action == "new":
            return s.new_tab(url=url, isolated_context=isolatedContext)
        if action == "close":
            return s.close_tab(int(index) if index is not None else None)
        if action == "select":
            if index is None:
                raise ToolError("Tab index is required for select.")
            return s.select_tab(int(index))
        raise ToolError('Unknown action. Use "list", "new", "close" or "select".')
