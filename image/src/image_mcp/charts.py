"""Declarative charts rendered with bundled ECharts (SVG renderer)."""
from __future__ import annotations

import json
import math
from typing import Any

from .browser import render_document
from .themes import FONT_SANS, get_theme

CHART_TYPES = ("bar", "line", "area", "pie", "donut", "scatter", "radar")


def _hex_rgba(color: str, alpha: float) -> str:
    c = str(color).strip()
    if c.startswith("#"):
        h = c[1:]
        if len(h) == 3:
            h = "".join(ch * 2 for ch in h)
        if len(h) == 6:
            try:
                r, g, b = int(h[0:2], 16), int(h[2:4], 16), int(h[4:6], 16)
                return f"rgba({r}, {g}, {b}, {alpha})"
            except ValueError:
                pass
    return c


def _fmt_num(v: Any) -> str:
    try:
        f = float(v)
    except (TypeError, ValueError):
        return str(v)
    if abs(f - round(f)) < 1e-9:
        return f"{int(round(f)):,}"
    if abs(f) >= 1000:
        return f"{f:,.0f}"
    return f"{f:,.2f}".rstrip("0").rstrip(".")


def _strip_braces(s: Any) -> str:
    return str(s or "").replace("{", "").replace("}", "")


def _as_series(raw: Any) -> list[dict[str, Any]]:
    if raw is None:
        return []
    if isinstance(raw, dict):
        raw = [raw]
    if not isinstance(raw, list):
        raise ValueError("'series' must be a list of series objects.")
    out: list[dict[str, Any]] = []
    for i, item in enumerate(raw):
        if not isinstance(item, dict):
            raise ValueError(f"series[{i}] must be an object with 'name' and 'values'.")
        out.append(item)
    return out


def _validate_type(spec: dict[str, Any]) -> str:
    t = str(spec.get("type") or spec.get("chart_type") or "").strip().lower().replace("-", "_")
    aliases = {
        "doughnut": "donut",
        "horizontal_bar": "bar",
        "stacked_bar": "bar",
        "area_chart": "area",
        "line_chart": "line",
        "bar_chart": "bar",
        "pie_chart": "pie",
        "scatter_plot": "scatter",
    }
    t = aliases.get(t, t)
    if t not in CHART_TYPES:
        raise ValueError(f"Unknown chart type {t!r}. Use one of: {', '.join(CHART_TYPES)}.")
    return t


def build_chart_option(spec: dict[str, Any], *, theme_name: str, width: int, height: int) -> dict[str, Any]:
    if not isinstance(spec, dict):
        raise ValueError("Chart spec must be a JSON object.")
    ctype = _validate_type(spec)
    theme = get_theme(theme_name)
    bg = str(spec.get("background") or theme["bg"])
    ink = str(spec.get("ink") or theme["ink"])
    muted = str(spec.get("muted") or theme["muted"])
    grid_color = str(spec.get("grid") or theme["grid"])
    accent = str(spec.get("accent") or theme["accent"])
    palette = list(spec.get("palette") or theme["palette"])  # type: ignore[arg-type]
    if not palette:
        palette = ["#C2410C", "#0F5C5C", "#B7791F", "#3F6212"]

    title_text = str(spec.get("title") or "").strip()
    subtitle_text = str(spec.get("subtitle") or "").strip()
    source_text = str(spec.get("source") or spec.get("footnote") or "").strip()
    prefix = _strip_braces(spec.get("value_prefix", spec.get("prefix", "")))
    suffix = _strip_braces(spec.get("value_suffix", spec.get("unit", "")))

    title_height = (46 if title_text else 0) + (26 if subtitle_text else 0)
    top_block = 44 + title_height

    option: dict[str, Any] = {
        "backgroundColor": bg,
        "animation": False,
        "textStyle": {"fontFamily": FONT_SANS, "color": ink},
    }
    if title_text or subtitle_text:
        option["title"] = {
            "text": title_text,
            "subtext": subtitle_text,
            "left": 56,
            "top": 42,
            "itemGap": 8,
            "textStyle": {
                "fontFamily": FONT_SANS,
                "fontSize": 32,
                "fontWeight": 700,
                "color": ink,
            },
            "subtextStyle": {
                "fontFamily": FONT_SANS,
                "fontSize": 16,
                "fontWeight": 500,
                "color": muted,
                "lineHeight": 22,
            },
        }

    graphic: list[dict[str, Any]] = []
    if source_text:
        graphic.append(
            {
                "type": "text",
                "left": 56,
                "bottom": 24,
                "silent": True,
                "style": {
                    "text": source_text,
                    "fill": muted,
                    "font": f"500 13px {FONT_SANS}",
                },
            }
        )

    axis_label = {"color": muted, "fontSize": 13, "fontFamily": FONT_SANS, "fontWeight": 500}
    cat_axis_label = {**axis_label, "margin": 14, "hideOverlap": True}
    val_axis_label = {**axis_label, "margin": 12, "formatter": f"{prefix}{{value}}{suffix}"}
    split_line = {"show": True, "lineStyle": {"color": grid_color, "width": 1, "type": [4, 4]}}
    axis_line = {"lineStyle": {"color": grid_color, "width": 1.5}}

    # ---------------- Pie / Donut ----------------
    if ctype in ("pie", "donut"):
        data_raw = spec.get("data")
        items: list[dict[str, Any]] = []
        series_list = _as_series(spec.get("series"))
        if isinstance(data_raw, list) and data_raw:
            for i, d in enumerate(data_raw):
                if isinstance(d, dict):
                    items.append({"name": str(d.get("name", f"Item {i + 1}")), "value": d.get("value", 0)})
                elif isinstance(d, (list, tuple)) and len(d) >= 2:
                    items.append({"name": str(d[0]), "value": d[1]})
                else:
                    raise ValueError("For pie/donut, 'data' entries must be {name, value} objects.")
        else:
            labels = spec.get("labels")
            if not (isinstance(labels, list) and labels) or not series_list:
                raise ValueError("Pie/donut needs either 'data': [{name, value}] or 'labels' + 'series': [{values}].")
            vals = series_list[0].get("values") or series_list[0].get("data")
            if not isinstance(vals, list) or len(vals) != len(labels):
                raise ValueError("Pie/donut 'values' must be a list matching 'labels' length.")
            for name, val in zip(labels, vals):
                items.append({"name": str(name), "value": val})
        try:
            total = sum(float(it["value"]) for it in items)
        except (TypeError, ValueError):
            raise ValueError("Pie/donut values must be numeric.")
        if total <= 0:
            raise ValueError("Pie/donut values must sum to a positive number.")

        show_labels = spec.get("show_labels", spec.get("show_values", True))
        show_legend = spec.get("legend", not show_labels)
        series_color = series_list[0].get("color") if series_list else None

        bottom_reserve = 44 + (28 if show_legend else 0) + (24 if source_text else 0)
        center_y = (top_block + (height - bottom_reserve)) / 2 + 4
        usable_h = height - top_block - bottom_reserve
        radius = max(40, min(usable_h * 0.40, width * 0.23))
        inner = radius * 0.62 if ctype == "donut" else 0

        rich = {
            "name": {"color": ink, "fontSize": 14, "fontWeight": 600, "fontFamily": FONT_SANS, "lineHeight": 22},
            "value": {"color": ink, "fontSize": 14, "fontWeight": 700, "fontFamily": FONT_SANS, "lineHeight": 20},
            "pct": {"color": muted, "fontSize": 13, "fontWeight": 500, "fontFamily": FONT_SANS, "lineHeight": 20},
        }
        data_items = []
        for i, it in enumerate(items):
            try:
                val = float(it["value"])
            except (TypeError, ValueError):
                raise ValueError("Pie/donut values must be numeric.")
            pct = val / total * 100.0
            color = str(items[i].get("color") or series_color or palette[i % len(palette)])
            entry: dict[str, Any] = {
                "name": it["name"],
                "value": val,
                "itemStyle": {"color": color, "borderColor": bg, "borderWidth": 4, "borderRadius": 6 if ctype == "donut" else 2},
            }
            if show_labels:
                entry["label"] = {
                    "show": True,
                    "formatter": (
                        f"{{name|{it['name']}}}\n"
                        f"{{value|{prefix}{_fmt_num(val)}{suffix}}}  {{pct|{pct:.1f}%}}"
                    ),
                }
            else:
                entry["label"] = {"show": False}
                entry["labelLine"] = {"show": False}
            data_items.append(entry)

        option["series"] = [
            {
                "type": "pie",
                "radius": [inner, radius],
                "center": [width / 2, center_y],
                "startAngle": 90,
                "minAngle": 2,
                "avoidLabelOverlap": True,
                "itemStyle": {"borderColor": bg, "borderWidth": 4, "borderRadius": 6 if ctype == "donut" else 2},
                "label": {
                    "show": bool(show_labels),
                    "rich": rich,
                    "padding": [0, 0, 0, 0],
                },
                "labelLine": {"show": bool(show_labels), "length": 16, "length2": 14, "lineStyle": {"color": grid_color, "width": 1.5}},
                "emphasis": {"scale": False},
                "data": data_items,
            }
        ]
        if ctype == "donut" and spec.get("center_label", True):
            caption = str(spec.get("center_caption") or "Total")
            total_txt = f"{prefix}{_fmt_num(total)}{suffix}"
            graphic.extend(
                [
                    {
                        "type": "text",
                        "left": width / 2,
                        "top": center_y - 42,
                        "silent": True,
                        "style": {
                            "text": total_txt,
                            "textAlign": "center",
                            "textVerticalAlign": "middle",
                            "fill": ink,
                            "font": f"700 {max(26, int(radius * 0.27))}px {FONT_SANS}",
                        },
                    },
                    {
                        "type": "text",
                        "left": width / 2,
                        "top": center_y + 34,
                        "silent": True,
                        "style": {
                            "text": caption,
                            "textAlign": "center",
                            "textVerticalAlign": "middle",
                            "fill": muted,
                            "font": f"500 14px {FONT_SANS}",
                        },
                    },
                ]
            )
        if show_legend:
            option["legend"] = {
                "bottom": 28 if not source_text else 44,
                "left": "center",
                "icon": "roundRect",
                "itemWidth": 10,
                "itemHeight": 10,
                "itemGap": 18,
                "textStyle": {"color": muted, "fontSize": 13, "fontFamily": FONT_SANS, "fontWeight": 500},
            }
        if graphic:
            option["graphic"] = graphic
        return option

    # ---------------- Radar ----------------
    if ctype == "radar":
        series_list = _as_series(spec.get("series"))
        if not series_list:
            raise ValueError("Radar chart needs 'series': [{name, values}].")
        raw_inds = spec.get("indicators") or spec.get("axes") or spec.get("labels")
        if not isinstance(raw_inds, list) or not raw_inds:
            raise ValueError("Radar chart needs 'indicators': ['Speed', 'Quality', ...] or [{name, max}].")
        # Collect values first to derive defaults.
        all_vals: list[float] = []
        for s in series_list:
            vals = s.get("values")
            if not isinstance(vals, list) or len(vals) != len(raw_inds):
                raise ValueError("Each radar series needs 'values' matching the number of indicators.")
            try:
                all_vals.extend(float(v) for v in vals)
            except (TypeError, ValueError):
                raise ValueError("Radar series values must be numeric.")
        max_val = max(all_vals) if all_vals else 100.0
        mag = 10 ** math.floor(math.log10(max(1e-9, max_val))) if max_val > 0 else 1
        auto_max = math.ceil(max_val * 1.08 / mag) * mag
        indicators = []
        for ind in raw_inds:
            if isinstance(ind, dict):
                indicators.append({"name": str(ind.get("name", "")), "max": ind.get("max", auto_max)})
            else:
                indicators.append({"name": str(ind), "max": auto_max})

        show_legend = spec.get("legend", len(series_list) > 1)
        bottom_reserve = 44 + (28 if show_legend else 0) + (24 if source_text else 0)
        center_y = (top_block + (height - bottom_reserve)) / 2 + 2
        radius = max(50, min((height - top_block - bottom_reserve) * 0.40, width * 0.26))
        radar_series_data = []
        names = []
        for i, s in enumerate(series_list):
            name = str(s.get("name") or f"Series {i + 1}")
            color = str(s.get("color") or palette[i % len(palette)])
            names.append(name)
            radar_series_data.append(
                {
                    "name": name,
                    "value": [float(v) for v in s["values"]],
                    "symbol": "circle",
                    "symbolSize": 6,
                    "lineStyle": {"color": color, "width": 2.5},
                    "itemStyle": {"color": color},
                    "areaStyle": {"color": color, "opacity": 0.16},
                }
            )
        option["radar"] = {
            "indicator": indicators,
            "center": [width / 2, center_y],
            "radius": radius,
            "splitNumber": 4,
            "axisName": {"color": ink, "fontSize": 14, "fontWeight": 600, "fontFamily": FONT_SANS},
            "splitLine": {"lineStyle": {"color": grid_color, "width": 1}},
            "splitArea": {"show": False},
            "axisLine": {"lineStyle": {"color": grid_color, "width": 1}},
        }
        option["series"] = [{"type": "radar", "data": radar_series_data}]
        if show_legend:
            option["legend"] = {
                "top": 44,
                "right": 56,
                "icon": "roundRect",
                "itemWidth": 10,
                "itemHeight": 10,
                "itemGap": 16,
                "data": names,
                "textStyle": {"color": muted, "fontSize": 14, "fontFamily": FONT_SANS, "fontWeight": 500},
            }
        if graphic:
            option["graphic"] = graphic
        return option

    # ---------------- Cartesian: bar / line / area / scatter ----------------
    series_list = _as_series(spec.get("series"))
    if not series_list:
        raise ValueError(f"Chart type '{ctype}' needs 'series': [{{name, values}}].")
    labels = spec.get("labels")

    if ctype == "scatter":
        prepared: list[dict[str, Any]] = []
        for i, s in enumerate(series_list):
            pts = s.get("points", s.get("values", s.get("data")))
            if not isinstance(pts, list) or not pts:
                raise ValueError("Scatter series needs 'points': [[x, y], ...].")
            clean_pts = []
            for p in pts:
                if isinstance(p, dict):
                    clean_pts.append([float(p.get("x", 0)), float(p.get("y", 0))])
                elif isinstance(p, (list, tuple)) and len(p) >= 2:
                    clean_pts.append([float(p[0]), float(p[1])])
                else:
                    raise ValueError("Scatter points must be [x, y] pairs.")
            prepared.append({**s, "_points": clean_pts})
        show_legend = spec.get("legend", len(series_list) > 1)
    else:
        if not isinstance(labels, list) or not labels:
            raise ValueError(f"Chart type '{ctype}' needs 'labels': ['A', 'B', ...].")
        prepared = []
        for i, s in enumerate(series_list):
            vals = s.get("values", s.get("data"))
            if not isinstance(vals, list) or len(vals) != len(labels):
                raise ValueError(f"series[{i}] ('{s.get('name', '')}') needs 'values' matching labels length ({len(labels)}).")
            clean = []
            for v in vals:
                if v is None:
                    clean.append(None)
                    continue
                try:
                    clean.append(float(v))
                except (TypeError, ValueError):
                    raise ValueError("Series values must be numeric (or null).")
            prepared.append({**s, "_values": clean})
        show_legend = spec.get("legend", len(series_list) > 1)

    raw_type = str(spec.get("type") or spec.get("chart_type") or "").strip().lower().replace("-", "_")
    horizontal = bool(spec.get("horizontal", raw_type == "horizontal_bar"))
    stacked = bool(spec.get("stacked", raw_type == "stacked_bar"))

    grid_top = top_block + 28 if not (not title_text and show_legend) else top_block + 46
    grid_bottom = 62 + (26 if source_text else 0)
    option["grid"] = {
        "left": 56,
        "right": 56,
        "top": grid_top,
        "bottom": grid_bottom,
        "containLabel": True,
    }
    if show_legend:
        option["legend"] = {
            "top": 46 if (title_text or subtitle_text) else 38,
            "right": 56,
            "icon": "roundRect",
            "itemWidth": 10,
            "itemHeight": 10,
            "itemGap": 18,
            "textStyle": {"color": muted, "fontSize": 14, "fontFamily": FONT_SANS, "fontWeight": 500},
            "data": [str(s.get("name") or f"Series {i + 1}") for i, s in enumerate(prepared)],
        }

    x_label_name = str(spec.get("x_label") or spec.get("x_axis") or "").strip()
    y_label_name = str(spec.get("y_label") or spec.get("y_axis") or "").strip()

    def value_axis(name: str = "") -> dict[str, Any]:
        ax: dict[str, Any] = {
            "type": "value",
            "axisLine": {"show": False},
            "axisTick": {"show": False},
            "splitLine": split_line,
            "axisLabel": val_axis_label,
            "min": spec.get("min"),
            "max": spec.get("max"),
        }
        if name:
            ax["name"] = name
            ax["nameLocation"] = "middle"
            ax["nameGap"] = 36
            ax["nameTextStyle"] = {"color": muted, "fontSize": 13, "fontWeight": 500, "fontFamily": FONT_SANS}
        # Drop None bounds so ECharts auto-scales.
        if ax["min"] is None:
            ax.pop("min")
        if ax["max"] is None:
            ax.pop("max")
        return ax

    def category_axis(name: str = "", inverse: bool = False) -> dict[str, Any]:
        ax: dict[str, Any] = {
            "type": "category",
            "data": [str(x) for x in labels],
            "axisTick": {"show": False},
            "axisLine": axis_line,
            "axisLabel": cat_axis_label,
            "splitLine": {"show": False},
        }
        if inverse:
            ax["inverse"] = True
        if name:
            ax["name"] = name
            ax["nameLocation"] = "middle"
            ax["nameGap"] = 36
            ax["nameTextStyle"] = {"color": muted, "fontSize": 13, "fontWeight": 500, "fontFamily": FONT_SANS}
        return ax

    series_out: list[dict[str, Any]] = []

    if ctype == "scatter":
        option["xAxis"] = value_axis(x_label_name)
        option["yAxis"] = value_axis(y_label_name)
        for i, s in enumerate(prepared):
            color = str(s.get("color") or palette[i % len(palette)])
            series_out.append(
                {
                    "name": str(s.get("name") or f"Series {i + 1}"),
                    "type": "scatter",
                    "data": s["_points"],
                    "symbolSize": s.get("symbol_size", 11),
                    "itemStyle": {"color": color, "opacity": 0.85, "borderColor": bg, "borderWidth": 1.5},
                }
            )
    elif ctype == "bar":
        if horizontal:
            option["xAxis"] = value_axis(x_label_name)
            option["yAxis"] = category_axis(y_label_name, inverse=True)
        else:
            option["xAxis"] = category_axis(x_label_name)
            option["yAxis"] = value_axis(y_label_name)
        n_cats = len(labels)
        explicit_labels = "show_values" in spec
        show_values = bool(spec.get("show_values", n_cats <= 16 and not stacked))
        multi = len(prepared) > 1
        for i, s in enumerate(prepared):
            color = str(s.get("color") or palette[i % len(palette)])
            stack_val = s.get("stack")
            if stack_val is None and stacked:
                stack_val = "total"
            radius = [6, 6, 0, 0] if not horizontal else [0, 6, 6, 0]
            if stack_val is not None and i < len(prepared) - 1:
                radius = [0, 0, 0, 0]
            item: dict[str, Any] = {
                "name": str(s.get("name") or f"Series {i + 1}"),
                "type": "bar",
                "data": s["_values"],
                "barMaxWidth": 34 if (multi and stack_val is None) else 46,
                "barGap": "18%",
                "itemStyle": {"color": color, "borderRadius": radius},
                "emphasis": {"disabled": True},
            }
            if stack_val is not None:
                item["stack"] = str(stack_val)
            if show_values or (explicit_labels and spec.get("show_values")):
                inside = stack_val is not None and not horizontal
                if inside:
                    item["label"] = {
                        "show": True,
                        "position": "inside",
                        "color": "#ffffff",
                        "fontSize": 12,
                        "fontWeight": 600,
                        "fontFamily": FONT_SANS,
                        "formatter": f"{prefix}{{c}}{suffix}",
                    }
                else:
                    item["label"] = {
                        "show": True,
                        "position": "right" if horizontal else "top",
                        "distance": 8,
                        "color": ink,
                        "fontSize": 13,
                        "fontWeight": 600,
                        "fontFamily": FONT_SANS,
                        "formatter": f"{prefix}{{c}}{suffix}",
                    }
            else:
                item["label"] = {"show": False}
            series_out.append(item)
    else:  # line / area
        option["xAxis"] = category_axis(x_label_name)
        option["yAxis"] = value_axis(y_label_name)
        explicit_labels = "show_values" in spec
        show_values = bool(spec.get("show_values", False))
        n_cats = len(labels)
        multi = len(prepared) > 1
        for i, s in enumerate(prepared):
            color = str(s.get("color") or palette[i % len(palette)])
            stack_val = s.get("stack")
            if stack_val is None and stacked:
                stack_val = "total"
            smooth = s.get("smooth", spec.get("smooth", ctype == "area"))
            show_symbol = bool(s.get("show_symbol", n_cats <= 14 or show_values))
            item: dict[str, Any] = {
                "name": str(s.get("name") or f"Series {i + 1}"),
                "type": "line",
                "data": s["_values"],
                "smooth": bool(smooth),
                "connectNulls": True,
                "showSymbol": show_symbol,
                "symbol": "circle",
                "symbolSize": 7,
                "lineStyle": {"width": 3, "color": color, "cap": "round", "join": "round"},
                "itemStyle": {"color": color, "borderColor": bg, "borderWidth": 2},
                "emphasis": {"disabled": True},
            }
            if ctype == "area":
                item["areaStyle"] = {
                    "color": {
                        "type": "linear",
                        "x": 0,
                        "y": 0,
                        "x2": 0,
                        "y2": 1,
                        "colorStops": [
                            {"offset": 0, "color": _hex_rgba(color, 0.34 if stack_val is None else 0.28)},
                            {"offset": 1, "color": _hex_rgba(color, 0.02 if stack_val is None else 0.10)},
                        ],
                    }
                }
                if stack_val is not None:
                    item["stack"] = str(stack_val)
            if show_values and (explicit_labels or not multi):
                item["label"] = {
                    "show": True,
                    "position": "top",
                    "distance": 8,
                    "color": ink,
                    "fontSize": 13,
                    "fontWeight": 600,
                    "fontFamily": FONT_SANS,
                    "formatter": f"{prefix}{{c}}{suffix}",
                }
            else:
                item["label"] = {"show": False}
            series_out.append(item)

    option["series"] = series_out
    if graphic:
        option["graphic"] = graphic
    return option


def build_chart_html(option: dict[str, Any], *, background: str) -> str:
    option_js = json.dumps(option, ensure_ascii=False).replace("</", "<\\/")
    return f"""<!doctype html>
<html><head><meta charset="utf-8">
<link rel="stylesheet" href="/__assets__/fonts.css">
<style>
html,body{{margin:0;padding:0;width:100%;height:100%;background:{background};overflow:hidden;}}
#chart{{width:100vw;height:100vh;}}
</style>
<script src="/__assets__/echarts/echarts.min.js"></script>
</head><body>
<div id="chart"></div>
<script>
window.addEventListener('load', async function () {{
  try {{
    if (document.fonts && document.fonts.ready) {{ await document.fonts.ready; }}
    var chart = echarts.init(document.getElementById('chart'), null, {{ renderer: 'svg' }});
    chart.setOption({option_js});
    await new Promise(function (r) {{ requestAnimationFrame(function () {{ requestAnimationFrame(r); }}); }});
  }} catch (e) {{
    window.__IMAGE_ERROR__ = (e && e.stack) ? e.stack : String(e);
  }}
  window.__IMAGE_READY__ = true;
}});
</script>
</body></html>"""


async def render_chart(
    spec: dict[str, Any],
    *,
    width: int = 1200,
    height: int = 720,
    scale: int = 2,
    theme: str = "paper",
) -> tuple[bytes, dict[str, Any]]:
    if isinstance(spec, str):
        try:
            spec = json.loads(spec)
        except json.JSONDecodeError as exc:
            raise ValueError(f"spec is not valid JSON: {exc}")
    if not isinstance(spec, dict):
        raise ValueError("spec must be a JSON object.")
    option = build_chart_option(spec, theme_name=theme, width=width, height=height)
    background = str(option.get("backgroundColor") or get_theme(theme)["bg"])
    html = build_chart_html(option, background=background)
    png, meta = await render_document(
        html,
        width=width,
        height=height,
        scale=scale,
        background=background,
        freeze_animations=False,
        ready_js="() => window.__IMAGE_READY__ === true",
        diagnostics=True,
        timeout_ms=25000,
        omit_request_warnings=True,
    )
    meta.update(
        {
            "engine": "echarts",
            "chart_type": str(spec.get("type") or spec.get("chart_type")),
            "theme": theme,
            "logical_width": width,
            "logical_height": height,
            "scale": scale,
        }
    )
    return png, meta
