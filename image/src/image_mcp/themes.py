"""Curated colour themes shared by charts, recipes and Three.js palettes."""
from __future__ import annotations

THEMES: dict[str, dict[str, object]] = {
    "paper": {
        "label": "Warm paper, charcoal ink, terracotta accent",
        "bg": "#F4EFE6",
        "ink": "#1B1813",
        "muted": "#6D6558",
        "grid": "#DDD3C3",
        "line": "#DDD3C3",
        "accent": "#C2410C",
        "palette": ["#C2410C", "#0F5C5C", "#B7791F", "#3F6212", "#7C2D12", "#475569", "#9D174D", "#0369A1"],
    },
    "editorial": {
        "label": "Gallery white, near-black ink, signal red accent",
        "bg": "#FAF7F1",
        "ink": "#12110F",
        "muted": "#6B6760",
        "grid": "#E3DDD2",
        "line": "#E3DDD2",
        "accent": "#D92D20",
        "palette": ["#D92D20", "#12110F", "#B08A2E", "#2B4C7E", "#2F7D4F", "#7A4E2D", "#0E7490", "#6D28D9"],
    },
    "midnight": {
        "label": "Deep navy-black, warm white ink, coral accent",
        "bg": "#0C1016",
        "ink": "#F1EEE7",
        "muted": "#8D97A3",
        "grid": "#232C37",
        "line": "#232C37",
        "accent": "#FF7A59",
        "palette": ["#FF7A59", "#3DD6C6", "#F5C451", "#6AA9FF", "#F28DB2", "#A3E635", "#C084FC", "#FB7185"],
    },
    "forest": {
        "label": "Deep forest green, bone ink, gold accent",
        "bg": "#0E1F1A",
        "ink": "#F0EFE6",
        "muted": "#9DB3A8",
        "grid": "#233B33",
        "line": "#233B33",
        "accent": "#E9C46A",
        "palette": ["#E9C46A", "#57CC99", "#F4A261", "#80ED99", "#E76F51", "#64B5F6", "#F28482", "#B7B7A4"],
    },
    "cobalt": {
        "label": "Deep cobalt blue, ivory ink, amber accent",
        "bg": "#0E2A47",
        "ink": "#F4F1EA",
        "muted": "#9DB1C7",
        "grid": "#1D3E60",
        "line": "#1D3E60",
        "accent": "#F2B441",
        "palette": ["#F2B441", "#5FC2FF", "#FF8A65", "#7DD3A8", "#E879F9", "#FDE68A", "#93C5FD", "#FCA5A5"],
    },
}

DEFAULT_THEME = "paper"
FONT_SANS = "'Inter', 'DejaVu Sans', sans-serif"
FONT_DISPLAY = "'Space Grotesk', 'Inter', sans-serif"


def get_theme(name: str | None) -> dict[str, object]:
    key = (name or DEFAULT_THEME).strip().lower()
    if key not in THEMES:
        raise ValueError(f"Unknown theme {name!r}. Available themes: {', '.join(THEMES)}")
    return THEMES[key]
