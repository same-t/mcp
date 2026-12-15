"""Parameterised HTML recipes with bundled fonts and themes."""
from __future__ import annotations

import html as html_lib
import re
from typing import Any

from .browser import render_document
from .config import RECIPES_DIR, clamp_int
from .themes import THEMES, get_theme

_PLACEHOLDER_RE = re.compile(r"\{\{\s*(\w+)\s*\}\}")

RECIPES: dict[str, dict[str, Any]] = {
    "quote_card": {
        "description": "Editorial 4:5 quote card with Playfair Display quote, attribution and accent rings.",
        "width": 1080,
        "height": 1350,
        "params": {
            "quote": {"default": "Simplicity is the ultimate sophistication.", "description": "Quote text (keep under ~220 characters)."},
            "author": {"default": "Leonardo da Vinci", "description": "Author name."},
            "role": {"default": "Artist & Engineer", "description": "Short descriptor under the author."},
            "eyebrow": {"default": "NOTE ON CRAFT", "description": "Small uppercase label top-left."},
            "index": {"default": "No. 01", "description": "Small label top-right."},
            "footer": {"default": "image-mcp", "description": "Small footer mark bottom-right."},
            "theme": {"default": "paper", "description": "Theme: paper, editorial, midnight, forest, cobalt."},
        },
    },
    "stat_card": {
        "description": "16:9 metric card: huge number, label, context, delta pill and decorative trend figure.",
        "width": 1200,
        "height": 675,
        "params": {
            "value": {"default": "94.2%", "description": "The headline metric (short, e.g. 94.2%, $4.8M, 12x)."},
            "label": {"default": "Customer satisfaction", "description": "What the metric measures."},
            "context": {"default": "Based on 12,480 responses collected in Q4 2026.", "description": "One supporting sentence."},
            "delta": {"default": "+8.4 pts vs Q3", "description": "Change pill text."},
            "eyebrow": {"default": "KEY METRIC", "description": "Small uppercase label top-left."},
            "source": {"default": "Source: Annual Customer Report", "description": "Small source note bottom-right."},
            "figure_no": {"default": "01", "description": "Figure number label top-right of the chart panel."},
            "figure_caption": {"default": "Momentum over the last 8 quarters", "description": "Caption under the decorative chart."},
            "theme": {"default": "midnight", "description": "Theme: paper, editorial, midnight, forest, cobalt."},
        },
    },
    "announcement": {
        "description": "1:1 bold poster with eyebrow pill, large headline, subline and footer.",
        "width": 1080,
        "height": 1080,
        "params": {
            "eyebrow": {"default": "NEW RELEASE", "description": "Small uppercase pill label."},
            "headline": {"default": "Ship visuals\nwithout a\ndesign team", "description": "Headline; use newlines for line breaks (max ~4 lines)."},
            "subline": {"default": "An MCP server that turns structured code into polished images: SVG, HTML, charts, 3D and more.", "description": "One or two supporting sentences."},
            "footer": {"default": "same-t / mcp", "description": "Footer mark bottom-left."},
            "tag": {"default": "image-mcp · v1.0", "description": "Mono label top-right."},
            "theme": {"default": "paper", "description": "Theme: paper, editorial, midnight, forest, cobalt."},
        },
    },
    "slide_title": {
        "description": "16:9 presentation title slide with editorial serif title and accent number panel.",
        "width": 1920,
        "height": 1080,
        "params": {
            "kicker": {"default": "QUARTERLY REVIEW", "description": "Small uppercase kicker."},
            "title": {"default": "Building the visual layer for text-only models", "description": "Slide title (max ~70 characters)."},
            "subtitle": {"default": "Architecture, results and the road to v2", "description": "Supporting subtitle."},
            "presenter": {"default": "Samet — Engineering", "description": "Presenter / team."},
            "date": {"default": "December 2026", "description": "Date or event label."},
            "slide_no": {"default": "01", "description": "Big number on the accent panel (e.g. 01)."},
            "theme": {"default": "midnight", "description": "Theme: paper, editorial, midnight, forest, cobalt."},
        },
    },
    "feature_cards": {
        "description": "16:9 infographic with header, three feature cards and footer.",
        "width": 1600,
        "height": 900,
        "params": {
            "eyebrow": {"default": "HOW IT WORKS", "description": "Small uppercase kicker."},
            "title": {"default": "Three layers, one renderer", "description": "Section title."},
            "subtitle": {"default": "A warm headless Chromium pool renders markup, charts and WebGL scenes with bundled fonts and deterministic output.", "description": "One supporting sentence."},
            "item1_title": {"default": "Compose", "description": "Card 1 title."},
            "item1_text": {"default": "Write HTML, SVG, ECharts specs or a Three.js scene. Pick a theme and let the bundled typography do the heavy lifting.", "description": "Card 1 body."},
            "item2_title": {"default": "Render", "description": "Card 2 title."},
            "item2_text": {"default": "A warm Chromium instance captures a 2x PNG in a few hundred milliseconds, with resvg for shapes-only SVG.", "description": "Card 2 body."},
            "item3_title": {"default": "Review", "description": "Card 3 title."},
            "item3_text": {"default": "Text diagnostics report clipped overflow, low contrast, missing images and blocked requests so the model can iterate.", "description": "Card 3 body."},
            "footer": {"default": "image-mcp", "description": "Footer left text."},
            "page_label": {"default": "01 / 01", "description": "Footer right text."},
            "theme": {"default": "paper", "description": "Theme: paper, editorial, midnight, forest, cobalt."},
        },
    },
}


def _recipe(name: str) -> dict[str, Any]:
    key = (name or "").strip().lower()
    if key not in RECIPES:
        raise ValueError(f"Unknown recipe {name!r}. Available recipes: {', '.join(RECIPES)}")
    return RECIPES[key]


def list_recipes() -> dict[str, Any]:
    items = []
    for name, spec in RECIPES.items():
        items.append(
            {
                "name": name,
                "description": spec["description"],
                "width": spec["width"],
                "height": spec["height"],
                "params": [
                    {"name": p, "default": meta["default"], "description": meta["description"]}
                    for p, meta in spec["params"].items()
                ],
            }
        )
    return {"recipes": items, "themes": {k: v["label"] for k, v in THEMES.items()}}


def get_recipe(name: str) -> dict[str, Any]:
    spec = _recipe(name)
    key = name.strip().lower()
    template = (RECIPES_DIR / f"{key}.html").read_text(encoding="utf-8")
    return {
        "name": key,
        "description": spec["description"],
        "width": spec["width"],
        "height": spec["height"],
        "params": [
            {"name": p, "default": meta["default"], "description": meta["description"]}
            for p, meta in spec["params"].items()
        ],
        "html_template": template,
    }


def fill_recipe_template(name: str, params: dict[str, Any] | None) -> tuple[str, dict[str, Any], dict[str, Any]]:
    spec = _recipe(name)
    key = name.strip().lower()
    values: dict[str, Any] = {p: meta["default"] for p, meta in spec["params"].items()}
    if params:
        if not isinstance(params, dict):
            raise ValueError("params must be an object mapping parameter names to values.")
        for k, v in params.items():
            if k in values:
                values[k] = v
    theme = str(values.get("theme", "paper")).strip().lower()
    get_theme(theme)
    values["theme"] = theme
    template = (RECIPES_DIR / f"{key}.html").read_text(encoding="utf-8")

    def repl(match: re.Match[str]) -> str:
        k = match.group(1)
        if k not in values or values[k] is None:
            return ""
        return html_lib.escape(str(values[k])).replace("\n", "<br>")

    rendered = _PLACEHOLDER_RE.sub(repl, template)
    return rendered, values, spec


async def render_recipe(
    name: str,
    params: dict[str, Any] | None = None,
    *,
    width: int | None = None,
    height: int | None = None,
    scale: int = 2,
) -> tuple[bytes, dict[str, Any]]:
    document, values, spec = fill_recipe_template(name, params)
    w = clamp_int(width if width is not None else spec["width"], spec["width"], 64, 2560)
    h = clamp_int(height if height is not None else spec["height"], spec["height"], 64, 2560)
    scale = clamp_int(scale, 2, 1, 3)
    if w * scale > 4096:
        scale = max(1, 4096 // w)
    if h * scale > 4096:
        scale = max(1, 4096 // h)
    theme = values.get("theme", "paper")
    bg = str(get_theme(theme)["bg"])
    png, meta = await render_document(
        document,
        width=w,
        height=h,
        scale=scale,
        background=bg,
        freeze_animations=True,
        diagnostics=True,
        timeout_ms=20000,
        omit_request_warnings=True,
    )
    meta.update(
        {
            "engine": "recipe",
            "recipe": name.strip().lower(),
            "logical_width": w,
            "logical_height": h,
            "scale": scale,
            "theme": theme,
        }
    )
    return png, meta
