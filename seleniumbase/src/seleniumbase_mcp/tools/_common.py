from __future__ import annotations

from pathlib import Path
from typing import Any

from mcp.server.fastmcp.utilities.types import Image
from mcp.types import TextContent

from ..config import Config
from ..util import json_text


def save_text_result(cfg: Config, filename: str | None, text: str) -> str:
    if not filename:
        return text
    path = cfg.resolve_user_path(filename)
    path.write_text(text, encoding="utf-8")
    return f"{text}\n\nSaved to {cfg.format_path(path)}"


def save_json_result(cfg: Config, filename: str | None, value: Any) -> str:
    text = json_text(value)
    if not filename:
        return text
    path = cfg.resolve_user_path(filename)
    path.write_text(text, encoding="utf-8")
    return f"{text}\n\nSaved to {cfg.format_path(path)}"


def write_bytes_result(cfg: Config, filename: str | None, data: bytes, default_name: str) -> Path:
    if filename:
        path = cfg.resolve_user_path(filename)
    else:
        path = cfg.output_path / default_name
    path.write_bytes(data)
    return path


def image_result(
    cfg: Config,
    note: str,
    data: bytes,
    image_format: str = "png",
) -> Any:
    if cfg.image_responses == "omit":
        return note
    image = Image(data=data, format=image_format)
    if cfg.image_responses == "only":
        return image
    return [TextContent(type="text", text=note), image]


def result_block(title: str, value: Any) -> str:
    return f"### {title}\n```json\n{json_text(value)}\n```"
