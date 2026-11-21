"""Small helpers shared by the MCP tools."""

from __future__ import annotations

import json
import re
import time
from pathlib import Path
from typing import Any
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

from selenium.webdriver.common.keys import Keys

MAX_TEXT = 200_000

_KEY_ALIASES = {
    "enter": Keys.ENTER,
    "return": Keys.ENTER,
    "escape": Keys.ESCAPE,
    "esc": Keys.ESCAPE,
    "tab": Keys.TAB,
    "backspace": Keys.BACKSPACE,
    "delete": Keys.DELETE,
    "insert": Keys.INSERT,
    "home": Keys.HOME,
    "end": Keys.END,
    "pageup": Keys.PAGE_UP,
    "page_up": Keys.PAGE_UP,
    "pagedown": Keys.PAGE_DOWN,
    "page_down": Keys.PAGE_DOWN,
    "arrowleft": Keys.ARROW_LEFT,
    "arrowright": Keys.ARROW_RIGHT,
    "arrowup": Keys.ARROW_UP,
    "arrowdown": Keys.ARROW_DOWN,
    "left": Keys.ARROW_LEFT,
    "right": Keys.ARROW_RIGHT,
    "up": Keys.ARROW_UP,
    "down": Keys.ARROW_DOWN,
    "space": Keys.SPACE,
    " ": Keys.SPACE,
    "control": Keys.CONTROL,
    "ctrl": Keys.CONTROL,
    "shift": Keys.SHIFT,
    "alt": Keys.ALT,
    "option": Keys.ALT,
    "meta": Keys.META,
    "command": Keys.META,
    "cmd": Keys.META,
    "super": Keys.META,
    "num0": Keys.NUMPAD0,
    "numpad0": Keys.NUMPAD0,
}
for _i in range(1, 13):
    _KEY_ALIASES[f"f{_i}"] = getattr(Keys, f"F{_i}")


def now_stamp() -> str:
    return time.strftime("%Y-%m-%dT%H-%M-%S", time.localtime()) + f"-{int(time.time() * 1000) % 1000:03d}"


def truncate(text: Any, limit: int = MAX_TEXT) -> tuple[str, bool]:
    if text is None:
        return "", False
    if not isinstance(text, str):
        try:
            text = json.dumps(text, ensure_ascii=False, default=str, indent=2)
        except Exception:
            text = str(text)
    if len(text) <= limit:
        return text, False
    return text[:limit], True


def json_text(value: Any, limit: int = MAX_TEXT) -> str:
    text, truncated = truncate(value, limit)
    if truncated:
        text += "\n… (truncated)"
    return text


def parse_regex(raw: str) -> re.Pattern[str]:
    """Accept ``/pattern/flags`` (Playwright style) or a plain regexp."""
    pattern = raw.strip()
    flags = 0
    if len(pattern) > 2 and pattern.startswith("/"):
        last = pattern.rfind("/")
        if last > 0:
            body = pattern[1:last]
            flag_text = pattern[last + 1 :]
            for flag in flag_text:
                flags |= {
                    "i": re.IGNORECASE,
                    "m": re.MULTILINE,
                    "s": re.DOTALL,
                }.get(flag, 0)
            pattern = body
    return re.compile(pattern, flags)


def split_target(target: str) -> str:
    """Normalise ``e12``, ``[ref=e12]`` and ``ref=e12`` to ``e12``."""
    value = target.strip()
    if value.startswith("[") and value.endswith("]"):
        value = value[1:-1]
    if value.startswith("ref="):
        value = value[4:]
    if value.startswith("@e"):
        return value[1:]
    return value


def is_ref(target: str) -> bool:
    return bool(re.fullmatch(r"e\d+", split_target(target)))


def ref_attribute(target: str) -> str:
    return split_target(target)


def key_sequence(key: str) -> list[str]:
    """Turn Playwright key syntax (``Control+A``) into Selenium key presses."""
    if not key:
        return []
    if "+" in key and len(key) > 1:
        parts = [part.strip() for part in key.split("+") if part.strip()]
        result: list[str] = []
        for part in parts:
            result.append(_map_key(part))
        if len(result) > 1 and len(result[-1]) == 1 and result[-1].isalpha():
            result[-1] = result[-1].lower()
        return result
    return [_map_key(key)]


def _map_key(key: str) -> str:
    lower = key.lower()
    if lower in _KEY_ALIASES:
        return _KEY_ALIASES[lower]
    if len(key) > 1 and lower.startswith("arrow"):
        return _KEY_ALIASES.get(lower, key)
    return key


def redact_url(url: str, params: list[str]) -> str:
    if not params or not url:
        return url
    try:
        parts = urlsplit(url)
        names = {name.strip() for name in params if name.strip()}
        query = parse_qsl(parts.query, keep_blank_values=True)
        changed = False
        new_query = []
        for name, value in query:
            if name in names:
                new_query.append((name, "<redacted>"))
                changed = True
            else:
                new_query.append((name, value))
        fragment = parts.fragment
        if fragment and "=" in fragment:
            frag_query = parse_qsl(fragment, keep_blank_values=True)
            new_frag = []
            for name, value in frag_query:
                if name in names:
                    new_frag.append((name, "<redacted>"))
                    changed = True
                else:
                    new_frag.append((name, value))
            if new_frag != frag_query:
                fragment = urlencode(new_frag)
        if not changed:
            return url
        return urlunsplit((parts.scheme, parts.netloc, parts.path, urlencode(new_query), fragment))
    except Exception:
        return url


def ensure_dir(path: Path) -> Path:
    path.mkdir(parents=True, exist_ok=True)
    return path


def unique_path(path: Path) -> Path:
    if not path.exists():
        return path
    stem, suffix = path.stem, path.suffix
    for index in range(1, 10_000):
        candidate = path.with_name(f"{stem}-{index}{suffix}")
        if not candidate.exists():
            return candidate
    return path


def format_error(exc: BaseException) -> str:
    name = type(exc).__name__
    message = str(exc).strip() or name
    lower = message.lower()
    hint = ""
    if "session not created" in lower or "chrome instance exited" in lower:
        hint = (
            "\nHint: Chrome/Chromium could not start. Install a browser (or pass "
            "--executable-path), install chromedriver (`sbase get chromedriver`), "
            "and in containers pass --no-sandbox and --headless."
        )
    elif "no such driver" in lower or "chromedriver" in lower and "not" in lower:
        hint = "\nHint: run `sbase get chromedriver` to download a matching chromedriver."
    elif "elementclickintercepted" in name.lower():
        hint = "\nHint: another element is covering the target; close overlays or use JS evaluation."
    elif "staleelementreference" in name.lower():
        hint = "\nHint: the page changed. Call browser_snapshot again and use fresh refs."
    elif "unexpectedalertpresent" in name.lower() or "unhandled alert" in lower:
        hint = "\nHint: a dialog is open. Use browser_handle_dialog to accept or dismiss it."
    return f"{name}: {message}{hint}"
