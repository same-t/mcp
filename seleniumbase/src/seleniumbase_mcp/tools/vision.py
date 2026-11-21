from __future__ import annotations


def register(reg) -> None:
    tool = reg.tool
    s = reg.session

    @tool("browser_mouse_move_xy", title="Move mouse", caps=("vision",))
    def browser_mouse_move_xy(x: float, y: float) -> str:
        """Move mouse to a given position."""
        return s.mouse("move", x=x, y=y)

    @tool("browser_mouse_click_xy", title="Click", caps=("vision",))
    def browser_mouse_click_xy(
        x: float,
        y: float,
        button: str = "left",
        clickCount: float = 1,
        delay: float = 0,
    ) -> str:
        """Click mouse button at a given position."""
        message = s.mouse(
            "click",
            x=x,
            y=y,
            button=button,
            clickCount=int(clickCount),
            delay=int(delay),
        )
        return s.page_state(extra=message)

    @tool("browser_mouse_down", title="Press mouse down", caps=("vision",))
    def browser_mouse_down(button: str = "left") -> str:
        """Press mouse down."""
        return s.mouse("down", button=button)

    @tool("browser_mouse_up", title="Press mouse up", caps=("vision",))
    def browser_mouse_up(button: str = "left") -> str:
        """Press mouse up."""
        return s.mouse("up", button=button)

    @tool("browser_mouse_drag_xy", title="Drag mouse", caps=("vision",))
    def browser_mouse_drag_xy(startX: float, startY: float, endX: float, endY: float) -> str:
        """Drag left mouse button to a given position."""
        message = s.mouse("drag", startX=startX, startY=startY, endX=endX, endY=endY)
        return s.page_state(extra=message)

    @tool("browser_mouse_wheel", title="Scroll mouse wheel", caps=("vision",))
    def browser_mouse_wheel(deltaX: float, deltaY: float) -> str:
        """Scroll mouse wheel."""
        return s.mouse("wheel", deltaX=deltaX, deltaY=deltaY)
