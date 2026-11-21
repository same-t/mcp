from __future__ import annotations


def register(reg) -> None:
    tool = reg.tool
    s = reg.session

    @tool("browser_pdf_save", title="Save as PDF", read_only=True, caps=("pdf",))
    def browser_pdf_save(filename: str | None = None) -> str:
        """Save page as PDF."""
        path = s.pdf(filename)
        return f"PDF saved to {s.cfg.format_path(path)}"
