from __future__ import annotations

import time as _time
from typing import Any, Literal

from mcp.server.fastmcp.exceptions import ToolError
from mcp.server.fastmcp.utilities.types import Image
from pydantic import BaseModel, Field

from ..snapshot import find_in_snapshot
from ..util import json_text
from ._common import result_block, save_text_result


class FormField(BaseModel):
    name: str = Field(description="Human-readable field name")
    type: Literal["textbox", "checkbox", "radio", "combobox", "slider"] = Field(
        description="Type of the field"
    )
    target: str = Field(
        description="Exact target element reference from the page snapshot, or a unique element selector"
    )
    value: str = Field(
        description="Value to fill in the field. For a checkbox use true or false; "
        "for a combobox use the visible option text."
    )


def register(reg) -> None:
    tool = reg.tool
    s = reg.session
    cfg = reg.cfg

    # ------------------------------------------------------------- navigation
    @tool("browser_navigate", title="Navigate to a URL")
    def browser_navigate(url: str) -> str:
        """Navigate to a URL."""
        return s.navigate(url)

    @tool("browser_navigate_back", title="Go back")
    def browser_navigate_back() -> str:
        """Go back to the previous page in the history."""
        return s.back()

    @tool("browser_navigate_forward", title="Go forward", caps=("skills",))
    def browser_navigate_forward() -> str:
        """Go forward to the next page in the history."""
        return s.forward()

    @tool("browser_reload", title="Reload the page", caps=("skills",))
    def browser_reload() -> str:
        """Reload the current page."""
        return s.reload()

    @tool("browser_close", title="Close browser", start=False)
    def browser_close() -> str:
        """Close the browser and all open tabs."""
        return s.close()

    # ---------------------------------------------------------------- actions
    @tool("browser_click", title="Click")
    def browser_click(
        target: str,
        element: str | None = None,
        doubleClick: bool = False,
        button: str = "left",
        modifiers: list[str] | None = None,
    ) -> str:
        """Perform click on a web page."""
        message = s.click(target, double=doubleClick, button=button, modifiers=modifiers)
        return s.page_state(extra=message)

    @tool("browser_type", title="Type text")
    def browser_type(
        target: str,
        text: str,
        element: str | None = None,
        submit: bool = False,
        slowly: bool = False,
    ) -> str:
        """Type text into editable element."""
        message = s.type_text(target, text, submit=submit, slowly=slowly)
        return s.page_state(extra=message)

    @tool("browser_press_key", title="Press a key")
    def browser_press_key(key: str) -> str:
        """Press a key on the keyboard."""
        message = s.press(key)
        return s.page_state(extra=message)

    @tool("browser_press_sequentially", title="Type text key by key", caps=("skills",))
    def browser_press_sequentially(text: str, submit: bool = False) -> str:
        """Type text key by key on the keyboard."""
        message = s.press_sequentially(text, submit=submit)
        return s.page_state(extra=message)

    @tool("browser_keydown", title="Press a key down", caps=("skills",))
    def browser_keydown(key: str) -> str:
        """Press a key down on the keyboard."""
        return s.key_down(key)

    @tool("browser_keyup", title="Press a key up", caps=("skills",))
    def browser_keyup(key: str) -> str:
        """Press a key up on the keyboard."""
        return s.key_up(key)

    @tool("browser_hover", title="Hover mouse")
    def browser_hover(target: str, element: str | None = None) -> str:
        """Hover over element on page."""
        message = s.hover(target)
        return s.page_state(extra=message)

    @tool("browser_drag", title="Drag mouse")
    def browser_drag(
        startTarget: str,
        endTarget: str,
        startElement: str | None = None,
        endElement: str | None = None,
    ) -> str:
        """Perform drag and drop between two elements."""
        message = s.drag(startTarget, endTarget)
        return s.page_state(extra=message)

    @tool("browser_drop", title="Drop files or data onto an element")
    def browser_drop(
        target: str,
        element: str | None = None,
        paths: list[str] | None = None,
        data: dict[str, str] | None = None,
    ) -> str:
        """Drop files or MIME-typed data onto an element."""
        message = s.drop(target, paths=paths, data=data)
        return s.page_state(extra=message)

    @tool("browser_select_option", title="Select option")
    def browser_select_option(
        target: str,
        values: list[str],
        element: str | None = None,
    ) -> str:
        """Select an option in a dropdown."""
        message = s.select_option(target, values)
        return s.page_state(extra=message)

    @tool("browser_check", title="Check", caps=("skills",))
    def browser_check(target: str, element: str | None = None) -> str:
        """Check a checkbox or radio button."""
        message = s.check(target, True)
        return s.page_state(extra=message)

    @tool("browser_uncheck", title="Uncheck", caps=("skills",))
    def browser_uncheck(target: str, element: str | None = None) -> str:
        """Uncheck a checkbox or radio button."""
        message = s.check(target, False)
        return s.page_state(extra=message)

    @tool("browser_fill_form", title="Fill form")
    def browser_fill_form(fields: list[FormField]) -> str:
        """Fill multiple form fields."""
        if not fields:
            raise ToolError("At least one field is required.")
        actions: list[str] = []
        for field in fields:
            if field.type == "textbox":
                s.type_text(field.target, field.value)
            elif field.type == "slider":
                element = s.resolve(field.target)
                s.driver.execute_script(
                    "arguments[0].value = arguments[1];"
                    "arguments[0].dispatchEvent(new Event('input', {bubbles:true}));"
                    "arguments[0].dispatchEvent(new Event('change', {bubbles:true}));",
                    element,
                    field.value,
                )
            elif field.type in {"checkbox", "radio"}:
                s.check(field.target, field.value.strip().lower() == "true")
            elif field.type == "combobox":
                s.select_option(field.target, [field.value])
            actions.append(f"{field.type}: {field.name}")
        return s.page_state(extra="Filled form fields:\n" + "\n".join(f"- {item}" for item in actions))

    @tool("browser_file_upload", title="Upload files")
    def browser_file_upload(paths: list[str] | None = None) -> str:
        """Upload one or multiple files."""
        message = s.file_upload(paths)
        return s.page_state(extra=message)

    @tool("browser_handle_dialog", title="Handle a dialog")
    def browser_handle_dialog(accept: bool, promptText: str | None = None) -> str:
        """Handle a dialog."""
        message = s.handle_dialog(accept, promptText)
        return s.page_state(extra=message)

    @tool("browser_wait_for", title="Wait for")
    def browser_wait_for(
        time: float | None = None,
        text: str | None = None,
        textGone: str | None = None,
    ) -> str:
        """Wait for text to appear or disappear or a specified time to pass."""
        if text is None and textGone is None:
            seconds = min(max(float(time or 0), 0), 30)
            _time.sleep(seconds)
            return f"Waited {seconds:g} seconds."
        timeout_ms = int(float(time) * 1000) if time is not None else cfg.timeout_action
        deadline = _time.time() + max(0.1, timeout_ms / 1000)
        while _time.time() < deadline:
            present = False
            try:
                present = bool(
                    s.driver.execute_script(
                        "return window.__sbMcpHasText ? window.__sbMcpHasText(arguments[0]) : false;",
                        text or textGone or "",
                    )
                )
            except Exception:
                present = False
            if text is not None and present:
                return f'Text "{text}" appeared.'
            if textGone is not None and not present:
                return f'Text "{textGone}" disappeared.'
            _time.sleep(0.1)
        if text is not None and textGone is not None:
            raise ToolError(f'Timed out waiting for "{text}" to appear or "{textGone}" to disappear.')
        if text is not None:
            raise ToolError(f'Timed out waiting for text "{text}" to appear.')
        raise ToolError(f'Timed out waiting for text "{textGone}" to disappear.')

    # ---------------------------------------------------------------- scripts
    @tool("browser_evaluate", title="Evaluate JavaScript")
    def browser_evaluate(
        function: str,
        element: str | None = None,
        target: str | None = None,
        filename: str | None = None,
    ) -> str:
        """Evaluate JavaScript expression on page or element."""
        result = s.evaluate(function, target)
        text = json_text(result)
        if filename:
            return save_text_result(cfg, filename, text)
        return result_block("Evaluation result", result)

    @tool("browser_run_code_unsafe", title="Run Playwright code (unsafe)")
    def browser_run_code_unsafe(code: str | None = None, filename: str | None = None) -> str:
        """Run a Python/SeleniumBase code snippet against the live browser."""
        source = code
        if filename:
            path = cfg.resolve_user_path(filename)
            if not path.exists():
                raise ToolError(f"Code file not found: {filename}")
            source = path.read_text(encoding="utf-8")
        if not source:
            raise ToolError('Provide either "code" or "filename".')
        result = s.run_code(source)
        text = "Code executed successfully."
        if result is not None:
            text += "\n\n" + result_block("Result", result)
        return s.page_state(extra=text)

    # ---------------------------------------------------------------- console
    @tool("browser_console_messages", title="Get console messages", read_only=True)
    def browser_console_messages(
        level: Literal["error", "warning", "info", "debug"] = "info",
        all: bool | None = None,
        filename: str | None = None,
    ) -> str:
        """Returns all console messages."""
        text = s.format_console(level, bool(all))
        return save_text_result(cfg, filename, text)

    @tool("browser_console_clear", title="Clear console messages", read_only=True, caps=("skills",))
    def browser_console_clear() -> str:
        """Clear all console messages."""
        s.console.clear()
        try:
            s.driver.execute_script("if (window.__sbMcp) { window.__sbMcp.console = []; }")
        except Exception:
            pass
        return "Console messages cleared."

    # ---------------------------------------------------------------- network
    @tool("browser_network_requests", title="List network requests", read_only=True)
    def browser_network_requests(
        static: bool = False,
        filter: str | None = None,
        all: bool | None = None,
        filename: str | None = None,
    ) -> str:
        """Returns a numbered list of network requests since loading the page."""
        text = s.format_network_requests(
            include_static=bool(static), url_filter=filter, all_requests=bool(all)
        )
        return save_text_result(cfg, filename, text)

    @tool("browser_network_request", title="Show network request details", read_only=True)
    def browser_network_request(
        index: int,
        part: Literal[
            "request-headers", "request-body", "response-headers", "response-body"
        ]
        | None = None,
        filename: str | None = None,
    ) -> str:
        """Returns full details (headers and body) of a single network request."""
        text = s.network_request_details(index, part)
        return save_text_result(cfg, filename, text)

    @tool("browser_network_clear", title="Clear network requests", read_only=True, caps=("skills",))
    def browser_network_clear() -> str:
        """Clear all network requests."""
        return s.network_clear()

    # ---------------------------------------------------------------- snapshot
    @tool("browser_snapshot", title="Page snapshot", read_only=True)
    def browser_snapshot(
        target: str | None = None,
        filename: str | None = None,
        depth: float | None = None,
        boxes: bool | None = None,
    ) -> str:
        """Capture accessibility snapshot of the current page."""
        text = s.snapshot(target, depth=int(depth) if depth else None, boxes=boxes)
        if filename:
            path = cfg.resolve_user_path(filename)
            path.write_text(text, encoding="utf-8")
            return f"Snapshot saved to {cfg.format_path(path)}"
        return "### Page snapshot\n```yaml\n" + text.rstrip() + "\n```"

    @tool("browser_find", title="Find in page snapshot", read_only=True)
    def browser_find(
        text: str | None = None,
        regex: str | None = None,
        maxResults: float | None = None,
        filename: str | None = None,
    ) -> str:
        """Search the accessibility snapshot of the current page for text or a regex."""
        snapshot = s.snapshot()
        result = find_in_snapshot(
            snapshot,
            text=text,
            regex=regex,
            max_results=int(maxResults) if maxResults else None,
        )
        return save_text_result(cfg, filename, result)

    @tool("browser_take_screenshot", title="Take a screenshot", read_only=True)
    def browser_take_screenshot(
        element: str | None = None,
        target: str | None = None,
        type: str | None = None,
        filename: str | None = None,
        fullPage: bool = False,
        scale: Literal["css", "device"] = "css",
    ) -> Any:
        """Take a screenshot of the current page."""
        path, data, fmt = s.screenshot(
            target=target,
            full_page=fullPage,
            image_type=type,
            scale=scale,
            filename=filename,
        )
        note = f"Screenshot saved to {cfg.format_path(path)}"
        if cfg.image_responses == "only":
            return Image(data=data, format=fmt)
        if cfg.image_responses == "omit":
            return note
        from mcp.types import TextContent

        return [TextContent(type="text", text=note), Image(data=data, format=fmt)]

    @tool("browser_resize", title="Resize browser window")
    def browser_resize(width: float, height: float) -> str:
        """Resize the browser window."""
        return s.resize(int(width), int(height))

    # ---------------------------------------------------------------- emulation
    @tool("browser_emulate_media", title="Emulate media features")
    def browser_emulate_media(
        colorScheme: str | None = None,
        reducedMotion: str | None = None,
        forcedColors: str | None = None,
        contrast: str | None = None,
        media: str | None = None,
    ) -> str:
        """Emulate CSS media features for the page."""
        message = s.emulate_media(
            color_scheme=colorScheme,
            reduced_motion=reducedMotion,
            forced_colors=forcedColors,
            contrast=contrast,
            media=media,
        )
        return s.page_state(extra=message)

    # ---------------------------------------------------------------- webmcp
    @tool("browser_webmcp_list", title="List WebMCP tools", read_only=True, caps=("skills",))
    def browser_webmcp_list() -> str:
        """List the WebMCP tools registered by the page."""
        tools = s.driver.execute_script(
            "return (window.__sbMcp && window.__sbMcp.webmcp) || [];"
        )
        if not tools:
            return "The page has not registered any WebMCP tools."
        return "### WebMCP tools\n" + "\n".join(
            f"- {item.get('name')}: {item.get('description', '')}" for item in tools
        )

    @tool("browser_webmcp_call", title="Call a WebMCP tool", caps=("skills",))
    def browser_webmcp_call(
        name: str,
        params: dict[str, Any] | None = None,
        frame: str | None = None,
    ) -> str:
        """Call a WebMCP tool registered by the page."""
        try:
            s.driver.set_script_timeout(30)
            result = s.driver.execute_async_script(
                """
                const done = arguments[arguments.length - 1];
                const name = arguments[0];
                const params = arguments[1];
                try {
                  const tool = window.__sbMcp && window.__sbMcp.webmcpRefs[name];
                  if (!tool) { done({error: 'No WebMCP tool named ' + name}); return; }
                  Promise.resolve(tool.execute(params || {}))
                    .then(value => done({value}))
                    .catch(error => done({error: String(error)}));
                } catch (error) { done({error: String(error)}); }
                """,
                name,
                params or {},
            )
        finally:
            try:
                s.driver.set_script_timeout(30)
            except Exception:
                pass
        if isinstance(result, dict) and result.get("error"):
            raise ToolError(result["error"])
        return result_block("WebMCP result", result.get("value") if isinstance(result, dict) else result)
