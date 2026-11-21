from __future__ import annotations

import json
import os
import threading
from functools import partial
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer

import pytest

from seleniumbase_mcp.config import Config
from seleniumbase_mcp.server import create_server

LIVE = os.environ.get("SELENIUMBASE_MCP_LIVE") == "1"

pytestmark = pytest.mark.skipif(not LIVE, reason="set SELENIUMBASE_MCP_LIVE=1 to run browser tests")


PAGE = """<!doctype html>
<html><head><title>MCP Test</title></head><body>
<h1>Hello MCP</h1>
<label for="name">Name</label><input id="name" placeholder="Your name">
<label><input type="checkbox" id="check"> Remember me</label>
<input id="file" type="file" multiple>
<button id="go" onclick="document.getElementById('out').textContent='clicked'">Submit</button>
<div id="out">waiting</div>
<select id="pick"><option value="a">Alpha</option><option value="b">Beta</option></select>
<a href="#somewhere">A link</a>
</body></html>
"""


class _QuietHandler(SimpleHTTPRequestHandler):
    def log_message(self, *_args, **_kwargs):
        pass


@pytest.fixture()
def page_url(tmp_path):
    (tmp_path / "index.html").write_text(PAGE, encoding="utf-8")
    (tmp_path / "other.html").write_text(
        "<!doctype html><title>Other Page</title><h1>Other Page</h1>", encoding="utf-8"
    )
    handler = partial(_QuietHandler, directory=str(tmp_path))
    httpd = ThreadingHTTPServer(("127.0.0.1", 0), handler)
    thread = threading.Thread(target=httpd.serve_forever, daemon=True)
    thread.start()
    try:
        yield f"http://127.0.0.1:{httpd.server_address[1]}/index.html"
    finally:
        httpd.shutdown()


def _text(result) -> str:
    if isinstance(result, str):
        return result
    if isinstance(result, dict):
        return json.dumps(result)
    if isinstance(result, tuple):
        return "\n".join(_text(item) for item in result)
    if isinstance(result, list):
        return "\n".join(_text(item) for item in result)
    text = getattr(result, "text", None)
    return text or ""


@pytest.fixture()
def server(tmp_path):
    cfg = Config(
        headless=True,
        workspace=str(tmp_path),
        timeout_settle=0,
        executable_path=os.environ.get("SELENIUMBASE_MCP_CHROME") or None,
        output_dir=str(tmp_path / "out"),
    )
    mcp, session, cfg = create_server(cfg)
    yield mcp, session
    session.close()


async def test_live_click_and_snapshot(server, page_url):
    mcp, session = server
    result = await mcp.call_tool("browser_navigate", {"url": page_url})
    text = _text(result)
    assert "Page URL" in text
    assert "Hello MCP" in text

    result = await mcp.call_tool("browser_snapshot", {})
    snapshot = _text(result)
    assert "heading" in snapshot
    assert "[ref=" in snapshot

    ref = None
    for line in snapshot.splitlines():
        if 'button "Submit"' in line and "[ref=" in line:
            ref = line.split("[ref=")[1].split("]")[0]
            break
    assert ref
    result = await mcp.call_tool("browser_click", {"target": ref})
    assert "clicked" in _text(result)

    result = await mcp.call_tool(
        "browser_evaluate", {"function": "() => document.getElementById('out').textContent"}
    )
    assert "clicked" in _text(result)


async def test_live_form_and_storage(server, page_url):
    mcp, session = server
    await mcp.call_tool("browser_navigate", {"url": page_url})
    result = await mcp.call_tool(
        "browser_fill_form",
        {
            "fields": [
                {"name": "Name", "type": "textbox", "target": "#name", "value": "Samet"},
                {"name": "Pick", "type": "combobox", "target": "#pick", "value": "Beta"},
            ]
        },
    )
    assert "Filled form fields" in _text(result)
    value = session.resolve("#name").get_attribute("value")
    assert value == "Samet"

    await mcp.call_tool("browser_localstorage_set", {"key": "token", "value": "abc"})
    assert session.storage("local", "get", "token") == "abc"

    path = os.path.join(session.cfg.workspace_path, "state.json")
    await mcp.call_tool("browser_storage_state", {"filename": "state.json"})
    assert os.path.exists(path)

    shot = await mcp.call_tool("browser_take_screenshot", {"filename": "shot.png"})
    assert _item_types(shot).count("image") == 1
    assert os.path.exists(os.path.join(session.cfg.workspace_path, "shot.png"))


async def test_live_relative_tabs_upload_and_recording(server, page_url, tmp_path):
    mcp, session = server
    await mcp.call_tool("browser_navigate", {"url": page_url})
    snapshot = _text(await mcp.call_tool("browser_snapshot", {}))
    assert 'checkbox "Remember me"' in snapshot

    result = await mcp.call_tool(
        "browser_tabs", {"action": "new", "url": "/other.html"}
    )
    assert "Other Page" in _text(result)
    await mcp.call_tool("browser_tabs", {"action": "close", "index": 1})

    (tmp_path / "a.txt").write_text("A", encoding="utf-8")
    (tmp_path / "b.txt").write_text("B", encoding="utf-8")
    await mcp.call_tool("browser_click", {"target": "#file"})
    await mcp.call_tool(
        "browser_file_upload",
        {"paths": [str(tmp_path / "a.txt"), str(tmp_path / "b.txt")]},
    )
    assert session.driver.execute_script(
        "return document.getElementById('file').files.length;"
    ) == 2
    assert len(session.driver.window_handles) == 1

    await mcp.call_tool("browser_start_recording", {})
    await mcp.call_tool("browser_type", {"target": "#name", "text": "Rec"})
    code = _text(await mcp.call_tool("browser_stop_recording", {}))
    assert "sb.type" in code


def _item_types(result) -> list[str]:
    if isinstance(result, (list, tuple)):
        return [kind for item in result for kind in _item_types(item)]
    return [str(getattr(result, "type", ""))]
