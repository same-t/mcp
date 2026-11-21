from __future__ import annotations

from typing import Any

from mcp.server.fastmcp.utilities.types import Image
from mcp.types import TextContent

from ..util import json_text, split_target


def register(reg) -> None:
    tool = reg.tool
    s = reg.session

    @tool("browser_annotate", title="Annotate the current page", read_only=True, caps=("devtools",))
    def browser_annotate() -> Any:
        """Open annotation mode, wait for the user to draw, then return the result."""
        annotations, _, png = s.annotate()
        text = (
            "### Annotations\n```json\n"
            + json_text(annotations)
            + "\n```\n\n"
            + s.page_state()
        )
        if s.cfg.headless:
            text += (
                "\n\nNote: the browser is headless, so nobody could draw on the page. "
                "Run headed to use interactive annotations."
            )
        if s.cfg.image_responses == "only":
            return [Image(data=png, format="png")]
        result: list[Any] = [TextContent(type="text", text=text)]
        if s.cfg.image_responses != "omit":
            result.append(Image(data=png, format="png"))
        return result

    @tool("browser_highlight", title="Highlight element", read_only=True, caps=("devtools",))
    def browser_highlight(
        element: str | None = None,
        target: str = "",
        style: str | None = None,
    ) -> str:
        """Show a persistent highlight overlay around the element on the page."""
        if not target:
            raise ValueError("target is required")
        key = split_target(target)
        return s.highlight(key, target, style)

    @tool("browser_hide_highlight", title="Hide element highlight", read_only=True, caps=("devtools",))
    def browser_hide_highlight(element: str | None = None, target: str | None = None) -> str:
        """Remove a highlight overlay previously added for the element."""
        key = split_target(target) if target else None
        return s.hide_highlight(key)

    @tool("browser_resume", title="Resume paused script execution", caps=("devtools",))
    def browser_resume(step: bool | None = None, location: str | None = None) -> str:
        """Resume script execution after it was paused."""
        return s.resume()

    # ---------------------------------------------------------------- recorder
    @tool("browser_start_recording", title="Start recording user actions", read_only=True, caps=("devtools",))
    def browser_start_recording() -> str:
        """Start recording actions that the user performs in the browser."""
        return s.start_recording()

    @tool("browser_stop_recording", title="Stop recording user actions", read_only=True, caps=("devtools",))
    def browser_stop_recording() -> str:
        """Stop recording and return the recorded actions as SeleniumBase code."""
        return s.stop_recording()

    # ----------------------------------------------------------------- tracing
    @tool("browser_start_tracing", title="Start tracing", read_only=True, caps=("devtools",))
    def browser_start_tracing() -> str:
        """Start trace recording."""
        return s.start_tracing()

    @tool("browser_stop_tracing", title="Stop tracing", read_only=True, caps=("devtools",))
    def browser_stop_tracing() -> str:
        """Stop trace recording."""
        return s.stop_tracing()

    # ------------------------------------------------------------------- video
    @tool("browser_start_video", title="Start video", read_only=True, caps=("devtools",))
    def browser_start_video(
        filename: str | None = None,
        size: dict[str, int] | None = None,
        fps: float | None = None,
        cursor: bool | None = None,
    ) -> str:
        """Start video recording."""
        return s.start_video(filename=filename, size=size, fps=int(fps) if fps else None, cursor=cursor)

    @tool("browser_stop_video", title="Stop video", read_only=True, caps=("devtools",))
    def browser_stop_video() -> str:
        """Stop video recording."""
        return s.stop_video()

    @tool("browser_video_chapter", title="Video chapter", read_only=True, caps=("devtools",))
    def browser_video_chapter(
        title: str,
        description: str | None = None,
        duration: float | None = None,
    ) -> str:
        """Add a chapter marker to the video recording."""
        return s.video_chapter(title, description, int(duration) if duration else None)

    @tool("browser_video_show_actions", title="Show action overlays", read_only=True, caps=("devtools",))
    def browser_video_show_actions(
        duration: float | None = None,
        position: str | None = None,
        cursor: str | None = None,
        style: dict[str, str] | None = None,
    ) -> str:
        """Annotate subsequent actions performed on the page."""
        return s.video_show_actions(
            duration=int(duration) if duration else None,
            position=position,
            cursor=cursor,
            style=style,
        )

    @tool("browser_video_hide_actions", title="Hide action overlays", read_only=True, caps=("devtools",))
    def browser_video_hide_actions() -> str:
        """Stop annotating actions performed on the page."""
        return s.video_hide_actions()
