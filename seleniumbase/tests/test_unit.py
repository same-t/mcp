from __future__ import annotations

import json

import pytest

from seleniumbase_mcp.config import CORE_CAPABILITIES, Config, _parse_caps
from seleniumbase_mcp.server import create_server
from seleniumbase_mcp.snapshot import find_in_snapshot
from seleniumbase_mcp.util import key_sequence, parse_regex, redact_url, split_target

EXPECTED_TOOLS = {
    # core
    "browser_click",
    "browser_close",
    "browser_console_messages",
    "browser_drag",
    "browser_drop",
    "browser_emulate_media",
    "browser_evaluate",
    "browser_file_upload",
    "browser_fill_form",
    "browser_find",
    "browser_handle_dialog",
    "browser_hover",
    "browser_navigate",
    "browser_navigate_back",
    "browser_network_request",
    "browser_network_requests",
    "browser_press_key",
    "browser_resize",
    "browser_run_code_unsafe",
    "browser_select_option",
    "browser_snapshot",
    "browser_take_screenshot",
    "browser_type",
    "browser_wait_for",
    # tabs
    "browser_tabs",
    # config
    "browser_get_config",
    # network capability
    "browser_network_state_set",
    "browser_route",
    "browser_route_list",
    "browser_unroute",
    # storage capability
    "browser_cookie_clear",
    "browser_cookie_delete",
    "browser_cookie_get",
    "browser_cookie_list",
    "browser_cookie_set",
    "browser_localstorage_clear",
    "browser_localstorage_delete",
    "browser_localstorage_get",
    "browser_localstorage_list",
    "browser_localstorage_set",
    "browser_sessionstorage_clear",
    "browser_sessionstorage_delete",
    "browser_sessionstorage_get",
    "browser_sessionstorage_list",
    "browser_sessionstorage_set",
    "browser_set_storage_state",
    "browser_storage_state",
    # devtools capability
    "browser_annotate",
    "browser_hide_highlight",
    "browser_highlight",
    "browser_resume",
    "browser_start_recording",
    "browser_start_tracing",
    "browser_start_video",
    "browser_stop_recording",
    "browser_stop_tracing",
    "browser_stop_video",
    "browser_video_chapter",
    "browser_video_hide_actions",
    "browser_video_show_actions",
    # vision capability
    "browser_mouse_click_xy",
    "browser_mouse_down",
    "browser_mouse_drag_xy",
    "browser_mouse_move_xy",
    "browser_mouse_up",
    "browser_mouse_wheel",
    # pdf capability
    "browser_pdf_save",
    # testing capability
    "browser_generate_locator",
    "browser_verify_element_visible",
    "browser_verify_list_visible",
    "browser_verify_text_visible",
    "browser_verify_value",
}

SKILL_TOOLS = {
    "browser_navigate_forward",
    "browser_reload",
    "browser_press_sequentially",
    "browser_keydown",
    "browser_keyup",
    "browser_check",
    "browser_uncheck",
    "browser_console_clear",
    "browser_network_clear",
    "browser_webmcp_list",
    "browser_webmcp_call",
}


async def test_default_tool_surface_matches_playwright_mcp():
    mcp, session, _ = create_server(Config())
    try:
        tools = await mcp.list_tools()
        names = {tool.name for tool in tools}
        assert names == EXPECTED_TOOLS
        assert len(names) == 72
    finally:
        session.close()


async def test_skill_tools_are_opt_in():
    mcp, session, _ = create_server(Config(capabilities={"core", "skills", "storage"}))
    try:
        names = {tool.name for tool in await mcp.list_tools()}
        assert SKILL_TOOLS <= names
        assert "browser_localstorage_get" in names
        assert "browser_pdf_save" not in names
    finally:
        session.close()


async def test_key_tool_schemas():
    mcp, session, _ = create_server(Config())
    try:
        tools = {tool.name: tool for tool in await mcp.list_tools()}
        click = tools["browser_click"].inputSchema
        assert "target" in click["properties"]
        assert "doubleClick" in click["properties"]
        fill = tools["browser_fill_form"].inputSchema
        assert fill["properties"]["fields"]["type"] == "array"
        assert "FormField" in json.dumps(fill)
        assert "value" in json.dumps(fill)
        network = tools["browser_network_request"].inputSchema
        assert "request-headers" in json.dumps(network["properties"]["part"])
    finally:
        session.close()


def test_defaults_and_idle_timeout():
    from seleniumbase_mcp.config import load_config

    assert load_config(["--headless"]).idle_timeout == 3_600_000
    assert load_config([]).idle_timeout == 0
    assert Config().capabilities == CORE_CAPABILITIES
    assert Config().uc is True
    assert load_config(["--no-uc"]).uc is False


def test_capability_parsing():
    caps = _parse_caps("core,vision,skills")
    assert {"core", "vision"} <= caps
    assert "skills" in caps
    with pytest.raises(SystemExit):
        _parse_caps("not-a-cap")


def test_viewport_and_device_config():
    from seleniumbase_mcp.config import DEVICE_PRESETS

    cfg = Config(viewport=(800, 600))
    assert cfg.viewport == (800, 600)
    assert "iPhone 15" in DEVICE_PRESETS


def test_relative_url_resolution():
    from seleniumbase_mcp.session import BrowserSession

    session = BrowserSession(Config())
    session.url = lambda: "http://127.0.0.1:18080/index.html"  # type: ignore[method-assign]
    assert session._validate_url("/second.html") == "http://127.0.0.1:18080/second.html"
    assert session._validate_url("second.html") == "http://127.0.0.1:18080/second.html"
    assert session._validate_url("?q=1") == "http://127.0.0.1:18080/index.html?q=1"
    assert session._validate_url("data.json") == "http://127.0.0.1:18080/data.json"
    assert session._validate_url("example.com") == "https://example.com"
    assert session._validate_url("//cdn.example.com/a.js") == "http://cdn.example.com/a.js"
    assert session._validate_url("data:text/html,hi") == "data:text/html,hi"


def test_workspace_path_guard(tmp_path, monkeypatch):
    cfg = Config(workspace=str(tmp_path), allow_unrestricted_file_access=False)
    inside = cfg.resolve_user_path("shots/a.png")
    assert inside == (tmp_path / "shots" / "a.png").resolve()
    with pytest.raises(PermissionError):
        cfg.resolve_user_path("/etc/passwd")
    cfg.allow_unrestricted_file_access = True
    assert cfg.resolve_user_path("/tmp/outside.txt")


def test_snapshot_search():
    snapshot = "\n".join(
        [
            '- generic [ref=e1]:',
            '  - banner [ref=e2]:',
            '    - heading "Example Domain" [level=1] [ref=e3]',
            '  - paragraph [ref=e4]: This domain is for documentation examples.',
            '  - link "More information..." [ref=e5]:',
            '    /url: https://iana.org/domains/example',
        ]
    )
    result = find_in_snapshot(snapshot, text="documentation")
    assert "paragraph [ref=e4]" in result
    assert "heading" not in result
    result = find_in_snapshot(snapshot, regex="/link/i")
    assert 'link "More information..."' in result
    assert "No matches" in find_in_snapshot(snapshot, text="nope")


def test_registry_helpers():
    assert split_target("[ref=e12]") == "e12"
    assert split_target("@e3") == "e3"
    assert key_sequence("ArrowLeft")[0].endswith("\ue012")
    assert key_sequence("Control+A")[0].endswith("\ue009")
    assert key_sequence("Control+A")[1] == "a"
    assert parse_regex("/api/.*user/i").search("https://x/API/1/user")
    assert redact_url("https://x/?token=abc&x=1", ["token"]).endswith("token=%3Credacted%3E&x=1")
