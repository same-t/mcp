from __future__ import annotations


from mcp.server.fastmcp.exceptions import ToolError

from ..util import json_text


def register(reg) -> None:
    tool = reg.tool
    s = reg.session

    # ------------------------------------------------------------------ cookies
    @tool("browser_cookie_list", title="List cookies", read_only=True, caps=("storage",))
    def browser_cookie_list(domain: str | None = None, path: str | None = None) -> str:
        """List all cookies (optionally filtered by domain/path)."""
        cookies = s.cookies_list(domain=domain, path=path)
        return json_text(cookies)

    @tool("browser_cookie_get", title="Get cookie", read_only=True, caps=("storage",))
    def browser_cookie_get(name: str) -> str:
        """Get a specific cookie by name."""
        cookie = s.cookie_get(name)
        if cookie is None:
            raise ToolError(f"Cookie not found: {name}")
        return json_text(cookie)

    @tool("browser_cookie_set", title="Set cookie", caps=("storage",))
    def browser_cookie_set(
        name: str,
        value: str,
        domain: str | None = None,
        path: str | None = None,
        expires: float | None = None,
        httpOnly: bool | None = None,
        secure: bool | None = None,
        sameSite: str | None = None,
    ) -> str:
        """Set a cookie with optional flags."""
        cookie = s.cookie_set(
            name,
            value,
            domain=domain,
            path=path,
            expires=int(expires) if expires is not None else None,
            http_only=httpOnly,
            secure=secure,
            same_site=sameSite,
        )
        return "Cookie set:\n" + json_text(cookie)

    @tool("browser_cookie_delete", title="Delete cookie", caps=("storage",))
    def browser_cookie_delete(
        name: str,
        domain: str | None = None,
        path: str | None = None,
    ) -> str:
        """Delete a specific cookie (optionally only on a given domain/path)."""
        return s.cookie_delete(name, domain=domain, path=path)

    @tool("browser_cookie_clear", title="Clear cookies", caps=("storage",))
    def browser_cookie_clear() -> str:
        """Clear all cookies."""
        s.driver.delete_all_cookies()
        return "All cookies cleared."

    # ------------------------------------------------------------- local storage
    @tool("browser_localstorage_list", title="List localStorage", read_only=True, caps=("storage",))
    def browser_localstorage_list() -> str:
        """List all localStorage key-value pairs."""
        return json_text(s.storage("local", "list"))

    @tool("browser_localstorage_get", title="Get localStorage item", read_only=True, caps=("storage",))
    def browser_localstorage_get(key: str) -> str:
        """Get a localStorage item by key."""
        value = s.storage("local", "get", key)
        if value is None:
            raise ToolError(f"localStorage key not found: {key}")
        return value

    @tool("browser_localstorage_set", title="Set localStorage item", caps=("storage",))
    def browser_localstorage_set(key: str, value: str) -> str:
        """Set a localStorage item."""
        s.storage("local", "set", key, value)
        return f"localStorage[{key!r}] set."

    @tool("browser_localstorage_delete", title="Delete localStorage item", caps=("storage",))
    def browser_localstorage_delete(key: str) -> str:
        """Delete a localStorage item."""
        s.storage("local", "delete", key)
        return f"localStorage[{key!r}] deleted."

    @tool("browser_localstorage_clear", title="Clear localStorage", caps=("storage",))
    def browser_localstorage_clear() -> str:
        """Clear all localStorage."""
        s.storage("local", "clear")
        return "localStorage cleared."

    # ----------------------------------------------------------- session storage
    @tool("browser_sessionstorage_list", title="List sessionStorage", read_only=True, caps=("storage",))
    def browser_sessionstorage_list() -> str:
        """List all sessionStorage key-value pairs."""
        return json_text(s.storage("session", "list"))

    @tool("browser_sessionstorage_get", title="Get sessionStorage item", read_only=True, caps=("storage",))
    def browser_sessionstorage_get(key: str) -> str:
        """Get a sessionStorage item by key."""
        value = s.storage("session", "get", key)
        if value is None:
            raise ToolError(f"sessionStorage key not found: {key}")
        return value

    @tool("browser_sessionstorage_set", title="Set sessionStorage item", caps=("storage",))
    def browser_sessionstorage_set(key: str, value: str) -> str:
        """Set a sessionStorage item."""
        s.storage("session", "set", key, value)
        return f"sessionStorage[{key!r}] set."

    @tool("browser_sessionstorage_delete", title="Delete sessionStorage item", caps=("storage",))
    def browser_sessionstorage_delete(key: str) -> str:
        """Delete a sessionStorage item."""
        s.storage("session", "delete", key)
        return f"sessionStorage[{key!r}] deleted."

    @tool("browser_sessionstorage_clear", title="Clear sessionStorage", caps=("storage",))
    def browser_sessionstorage_clear() -> str:
        """Clear all sessionStorage."""
        s.storage("session", "clear")
        return "sessionStorage cleared."

    # ------------------------------------------------------------ storage state
    @tool("browser_storage_state", title="Save storage state", read_only=True, caps=("storage",))
    def browser_storage_state(filename: str | None = None) -> str:
        """Save storage state (cookies, local storage) to a file."""
        return s.storage_state(filename)

    @tool("browser_set_storage_state", title="Restore storage state", caps=("storage",))
    def browser_set_storage_state(filename: str) -> str:
        """Restore storage state from a file."""
        return s.set_storage_state(filename)
