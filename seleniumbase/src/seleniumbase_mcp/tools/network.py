from __future__ import annotations

from typing import Literal


def register(reg) -> None:
    tool = reg.tool
    s = reg.session

    @tool("browser_network_state_set", title="Set network state", caps=("network",))
    def browser_network_state_set(state: Literal["online", "offline"]) -> str:
        """Sets the browser network state to online or offline."""
        return s.set_network_state(state)

    @tool("browser_route", title="Mock network requests", caps=("network",))
    def browser_route(
        pattern: str,
        status: float | None = None,
        body: str = "",
        contentType: str | None = None,
        headers: list[str] | None = None,
        removeHeaders: str | None = None,
    ) -> str:
        """Set up a route to mock network requests matching a URL pattern."""
        return s.route(
            pattern,
            int(status) if status is not None else None,
            body,
            contentType,
            headers,
            removeHeaders,
        )

    @tool("browser_route_list", title="List network routes", read_only=True, caps=("network",))
    def browser_route_list() -> str:
        """List all active network routes."""
        return s.route_list()

    @tool("browser_unroute", title="Remove network routes", caps=("network",))
    def browser_unroute(pattern: str | None = None) -> str:
        """Remove network routes matching a pattern (or all routes)."""
        return s.unroute(pattern)
