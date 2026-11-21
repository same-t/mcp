"""Tool registration, capability gating and uniform error/result handling."""

from __future__ import annotations

from functools import wraps
from typing import Any, Callable, Iterable

from mcp.server.fastmcp import FastMCP
from mcp.server.fastmcp.exceptions import ToolError
from mcp.types import ContentBlock, TextContent, ToolAnnotations

from .config import Config
from .session import BrowserSession
from .util import format_error


class Registry:
    def __init__(self, mcp: FastMCP, cfg: Config, session: BrowserSession):
        self.mcp = mcp
        self.cfg = cfg
        self.session = session
        self.registered: list[str] = []

    def _enabled(self, caps: Iterable[str]) -> bool:
        wanted = set(caps)
        if "core" in wanted:
            return True
        return bool(wanted & self.cfg.capabilities)

    def tool(
        self,
        name: str,
        title: str | None = None,
        read_only: bool = False,
        caps: Iterable[str] = ("core",),
        start: bool = True,
        settle: bool | None = None,
        description: str | None = None,
    ) -> Callable[[Callable[..., Any]], Callable[..., Any]]:
        def decorate(fn: Callable[..., Any]) -> Callable[..., Any]:
            if not self._enabled(caps):
                return fn

            @wraps(fn)
            def wrapper(*args: Any, **kwargs: Any) -> Any:
                session = self.session
                session.begin_tool(start=start)
                try:
                    result = fn(*args, **kwargs)
                    session.record_tool(name, kwargs)
                    return _redact_result(result, self.cfg)
                except ToolError:
                    raise
                except Exception as exc:
                    raise ToolError(format_error(exc)) from exc
                finally:
                    session.end_tool(
                        name,
                        settle=(not read_only) if settle is None else settle,
                    )

            wrapper.__name__ = name
            wrapper.__doc__ = description or fn.__doc__ or title
            annotations = ToolAnnotations(
                title=title,
                readOnlyHint=read_only,
                destructiveHint=False,
                idempotentHint=read_only,
                openWorldHint=True,
            )
            self.registered.append(name)
            try:
                return self.mcp.tool(
                    name=name,
                    title=title,
                    description=description,
                    annotations=annotations,
                    structured_output=False,
                )(wrapper)
            except TypeError:
                # Older FastMCP releases do not accept structured_output.
                return self.mcp.tool(
                    name=name,
                    title=title,
                    description=description,
                    annotations=annotations,
                )(wrapper)

        return decorate


def _redact_result(value: Any, cfg: Config) -> Any:
    if isinstance(value, str):
        return cfg.redact(value)
    if isinstance(value, TextContent):
        if value.text:
            value.text = cfg.redact(value.text)
        return value
    if isinstance(value, ContentBlock):
        return value
    if isinstance(value, (list, tuple)):
        return type(value)(_redact_result(item, cfg) for item in value)
    if isinstance(value, dict):
        return {key: _redact_result(item, cfg) for key, item in value.items()}
    return value
