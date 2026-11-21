"""Helpers for searching ARIA snapshots and formatting page state."""

from __future__ import annotations

import re
from dataclasses import dataclass

from .util import parse_regex


@dataclass
class SnapshotMatch:
    line_no: int
    line: str
    context: list[str]


def _indent(line: str) -> int:
    return len(line) - len(line.lstrip(" "))


def _ancestors(lines: list[str], index: int, limit: int = 4) -> list[str]:
    chain: list[str] = []
    current_indent = _indent(lines[index])
    cursor = index - 1
    while cursor >= 0 and len(chain) < limit:
        line = lines[cursor]
        if not line.strip():
            cursor -= 1
            continue
        indent = _indent(line)
        if indent < current_indent:
            chain.append(line)
            current_indent = indent
        cursor -= 1
    return list(reversed(chain))


def find_in_snapshot(
    snapshot: str,
    text: str | None = None,
    regex: str | None = None,
    max_results: int | None = None,
) -> str:
    if not text and not regex:
        raise ValueError("Provide either text or regex.")
    if text and regex:
        raise ValueError("Provide either text or regex, not both.")
    if regex:
        pattern = parse_regex(regex)
        def matches(line: str) -> bool:
            return bool(pattern.search(line))
    else:
        needle = text.casefold()
        def matches(line: str) -> bool:
            return needle in line.casefold()

    lines = snapshot.splitlines()
    hits = [index for index, line in enumerate(lines) if line.strip() and matches(line)]
    if not hits:
        what = f'text "{text}"' if text else f"regex /{regex}/"
        return f"No matches found for {what} in the current page snapshot."

    rendered: list[str] = []
    used: set[int] = set()
    for index in hits:
        if index in used:
            continue
        ancestors = _ancestors(lines, index)
        indent = _indent(lines[index])
        snippet = list(ancestors)
        for cursor in range(index, min(len(lines), index + 12)):
            line = lines[cursor]
            if cursor != index and line.strip() and _indent(line) < indent:
                break
            snippet.append(line)
            used.add(cursor)
        rendered.append("\n".join(snippet))
        if max_results and len(rendered) >= max_results:
            break
    header = f"Found {len(hits)} match(es) in the page snapshot"
    if max_results and len(hits) > max_results:
        header += f" (showing {max_results})"
    return header + ":\n\n" + "\n\n---\n\n".join(rendered)


def format_page_state(
    url: str,
    title: str,
    snapshot: str | None,
    dialog: str | None = None,
    extra: str | None = None,
) -> str:
    parts: list[str] = []
    if extra:
        parts.append(extra.rstrip())
    parts.append("### Page state")
    parts.append(f"- Page URL: {url}")
    parts.append(f"- Page Title: {title}")
    if dialog:
        parts.append(f"- Dialog: {dialog}")
    if snapshot:
        parts.append("- Page Snapshot:")
        parts.append("```yaml")
        parts.append(snapshot.rstrip())
        parts.append("```")
    return "\n".join(parts)


def snapshot_lines(snapshot: str) -> list[str]:
    return [line for line in snapshot.splitlines() if line.strip()]


def refs_in_snapshot(snapshot: str) -> list[str]:
    return re.findall(r"\[ref=(e\d+)\]", snapshot)
