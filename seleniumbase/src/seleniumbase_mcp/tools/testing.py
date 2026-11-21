from __future__ import annotations

import time
from typing import Literal

from mcp.server.fastmcp.exceptions import ToolError


def register(reg) -> None:
    tool = reg.tool
    s = reg.session
    cfg = reg.cfg

    @tool("browser_generate_locator", title="Create locator for element", read_only=True, caps=("testing",))
    def browser_generate_locator(target: str, element: str | None = None) -> str:
        """Generate locator for the given element to use in tests."""
        resolved = s.resolve(target)
        css = s.driver.execute_script(
            "return window.__sbMcpCssPath ? window.__sbMcpCssPath(arguments[0]) : '';", resolved
        )
        xpath = s.driver.execute_script(
            "return window.__sbMcpXPath ? window.__sbMcpXPath(arguments[0]) : '';", resolved
        )
        return (
            "### Locator\n"
            f"css={css}\n"
            f"xpath={xpath}\n\n"
            "SeleniumBase:\n"
            f'sb.click({str("css=" + css)!r})'
        )

    @tool("browser_verify_element_visible", title="Verify element visible", caps=("testing",))
    def browser_verify_element_visible(role: str, accessibleName: str) -> str:
        """Verify element is visible on the page."""
        name = accessibleName.replace("\\", "\\\\").replace('"', '\\"')
        spec = f'role={role}[name="{name}"]'
        deadline = time.time() + cfg.timeout_expect / 1000
        while time.time() < deadline:
            try:
                element = s.driver.execute_script(
                    "return window.__sbMcpFind ? window.__sbMcpFind(arguments[0]) : null;", spec
                )
                if element is not None and element.is_displayed():
                    return "Done"
            except Exception:
                pass
            time.sleep(0.1)
        raise ToolError(f'Element with role "{role}" and name "{accessibleName}" was not visible.')

    @tool("browser_verify_text_visible", title="Verify text visible", caps=("testing",))
    def browser_verify_text_visible(text: str) -> str:
        """Verify text is visible on the page."""
        if s.wait_for_text(text, gone=False, timeout_ms=cfg.timeout_expect):
            return "Done"
        raise ToolError(f'Text "{text}" was not visible.')

    @tool("browser_verify_list_visible", title="Verify list visible", caps=("testing",))
    def browser_verify_list_visible(element: str, target: str, items: list[str]) -> str:
        """Verify list is visible on the page."""
        resolved = s.resolve(target)
        if not resolved.is_displayed():
            raise ToolError(f'List "{element}" is not visible.')
        try:
            list_text = resolved.text or ""
        except Exception:
            list_text = ""
        for item in items:
            if item not in list_text:
                raise ToolError(f'Item "{item}" not found in the list.')
        return "Done"

    @tool("browser_verify_value", title="Verify value", caps=("testing",))
    def browser_verify_value(
        type: Literal["textbox", "checkbox", "radio", "combobox", "slider"],
        element: str,
        target: str,
        value: str,
    ) -> str:
        """Verify element value."""
        resolved = s.resolve(target)
        if type in {"checkbox", "radio"}:
            aria = resolved.get_attribute("aria-checked")
            if aria in {"true", "false"}:
                actual = aria
            else:
                try:
                    actual = "true" if resolved.is_selected() else "false"
                except Exception:
                    checked = resolved.get_attribute("checked")
                    actual = "true" if checked not in (None, "false") else "false"
            if actual != value.strip().lower():
                raise ToolError(f'Expected value "{value}", but got "{actual}"')
            return "Done"
        actual = resolved.get_attribute("value")
        if actual is None or actual == "":
            try:
                actual = resolved.text
            except Exception:
                actual = ""
        if type == "combobox":
            try:
                from selenium.webdriver.support.ui import Select

                selected = Select(resolved).first_selected_option.text
                if selected:
                    actual = selected
            except Exception:
                pass
        if str(actual) != value:
            raise ToolError(f'Expected value "{value}", but got "{actual}"')
        return "Done"
