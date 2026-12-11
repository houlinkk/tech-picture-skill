"""Data-driven chart rendering.

The chart is built from a tidy table (list of row dicts) plus an explicit mapping
of columns to roles. Legend entries, colours, tick labels and value labels are all
derived from the table, so editing the table and re-running produces a figure
whose legend and colour mapping still match the data by construction.
"""

from __future__ import annotations

import math

from .scene import PT_PER_MM, Scene, measure, mm

AXIS = "#333333"
GRID = "#DDE1E6"
TEXT = "#1A1A1A"
MUTED = "#5A6570"


def load_table(path: str) -> list[dict]:
    """Read a tidy table from CSV, TSV or JSON into a list of row dicts."""
    import csv
    import json
    import os

    suffix = os.path.splitext(path)[1].lower()
    if suffix == ".json":
        with open(path, "r", encoding="utf-8") as fh:
            payload = json.load(fh)
        if isinstance(payload, dict):
            for key in ("rows", "data", "records", "table"):
                if isinstance(payload.get(key), list):
                    payload = payload[key]
                    break
        if not isinstance(payload, list):
            raise ValueError(f"{path}: JSON does not contain a row list")
        return [dict(row) for row in payload]

    delimiter = "\t" if suffix in (".tsv", ".tab") else ","
    with open(path, "r", encoding="utf-8-sig", newline="") as fh:
        reader = csv.DictReader(fh, delimiter=delimiter)
        rows = []
        for raw in reader:
            row = {}
            for key, value in raw.items():
                if key is None:
                    continue
                text = (value or "").strip()
                try:
                    row[key] = float(text) if text and text.replace(".", "", 1).replace(
                        "-", "", 1).replace("e", "", 1).replace("E", "", 1).isdigit() else text
                except AttributeError:
                    row[key] = text
            rows.append(row)
    return rows


def nice_ticks(lo: float, hi: float, target: int = 5) -> list[float]:
    if hi <= lo:
        hi = lo + 1.0
    span = hi - lo
    raw = span / max(1, target)
    exp = math.floor(math.log10(raw)) if raw > 0 else 0
    base = 10.0 ** exp
    for mult in (1, 2, 2.5, 5, 10):
        step = mult * base
        if span / step <= target + 1:
            break
    start = math.floor(lo / step) * step
    ticks = []
    value = start
    while value <= hi + step * 0.5:
        ticks.append(round(value, 10))
        value += step
    return ticks


def _fmt_num(value: float) -> str:
    if abs(value) >= 1000:
        return f"{value:,.0f}"
    if abs(value) >= 100:
        return f"{value:.0f}"
    if abs(value) >= 1:
        return f"{value:g}"
    if value == 0:
        return "0"
    return f"{value:.3g}"


def render_chart(chart: dict, style: dict) -> tuple[Scene, dict]:
    """Render a chart from a mapping spec.

    ``chart`` keys: title, kind (bar|grouped_bar|stacked_bar|line|scatter),
    rows, x_field, series_field, value_field, error_field, unit, x_label,
    y_label, panel, note, source_table.
    """
    palette = list(style.get("palette") or [])
    rows = chart.get("rows") or []
    x_field = chart.get("x_field")
    series_field = chart.get("series_field")
    value_field = chart.get("value_field")
    err_field = chart.get("error_field")
    kind = (chart.get("kind") or "bar").lower()

    if not rows or not x_field or not value_field:
        raise ValueError("chart needs rows, x_field and value_field")

    categories: list[str] = []
    series: list[str] = []
    data: dict[tuple[str, str], float] = {}
    errors: dict[tuple[str, str], float] = {}
    for row in rows:
        x = str(row.get(x_field))
        s = str(row.get(series_field)) if series_field else "__single__"
        if x not in categories:
            categories.append(x)
        if s not in series:
            series.append(s)
        try:
            value = float(row.get(value_field))
        except (TypeError, ValueError):
            continue
        data[(x, s)] = data.get((x, s), 0.0) + value
        if err_field and row.get(err_field) not in (None, ""):
            try:
                errors[(x, s)] = float(row[err_field])
            except (TypeError, ValueError):
                pass

    colours = {}
    for i, s in enumerate(series):
        colours[s] = palette[i % len(palette)] if palette else "#0072B2"

    width_mm = float(chart.get("width_mm") or style.get("chart_width_mm") or 89.0)
    height_mm = float(chart.get("height_mm") or style.get("chart_height_mm") or 55.0)
    page_w = mm(width_mm)
    page_h = mm(height_mm)

    left, right, top, bottom = mm(15), mm(4), mm(12), mm(15)
    plot_w = page_w - left - right
    plot_h = page_h - top - bottom

    values = list(data.values()) or [0.0]
    stacked = kind in ("stacked_bar", "stacked")
    if stacked:
        totals = []
        for x in categories:
            totals.append(sum(v for (xx, _s), v in data.items() if xx == x))
        vmax = max(totals) if totals else 0.0
    else:
        vmax = max(values)
    vmin = min(0.0, min(values))
    ticks = nice_ticks(vmin, vmax * 1.08 if vmax > 0 else 1.0, 5)
    v_lo, v_hi = ticks[0], ticks[-1]

    def y_of(value: float) -> float:
        return top + plot_h - (value - v_lo) / (v_hi - v_lo) * plot_h

    scene = Scene(width_mm=width_mm, height_mm=height_mm,
                  title=chart.get("title") or "chart",
                  meta={"kind": "chart", "chart_kind": kind,
                        "source_table": chart.get("source_table", ""),
                        "n_categories": len(categories), "n_series": len(series),
                        "unit": chart.get("unit", "")})
    scene.layer("figure", "figure background")
    scene.layer("grid", "gridlines")
    scene.layer("axes", "axes")
    scene.layer("data", "data marks")
    scene.layer("errorbars", "error bars")
    scene.layer("labels", "text")
    scene.layer("legend", "legend")

    # Axes frame: only left and bottom spines, as in most journals.
    scene.polyline([(left, top), (left, top + plot_h), (left + plot_w, top + plot_h)],
                   stroke=AXIS, sw=0.8, layer="axes", eid="axis-frame")
    for tick in ticks:
        y = y_of(tick)
        scene.polyline([(left, y), (left + plot_w, y)], stroke=GRID, sw=0.4,
                       layer="grid", eid=f"grid-{tick}")
        scene.text(left - 3, y, _fmt_num(tick), size=float(style.get("tick_size", 5.6)),
                   anchor="end", va="middle", fill=MUTED, layer="labels",
                   eid=f"ytick-{tick}")

    n_cat = max(1, len(categories))
    slot = plot_w / n_cat
    bar_w = slot * (0.62 if len(series) == 1 else 0.78 / max(1, len(series)))

    for ci, cat in enumerate(categories):
        cx = left + slot * (ci + 0.5)
        scene.text(cx, top + plot_h + 5, cat, size=float(style.get("tick_size", 5.6)),
                   anchor="middle", va="top", fill=TEXT, layer="labels",
                   eid=f"xtick-{cat}")
        if kind in ("line", "scatter"):
            continue
        if stacked:
            base = 0.0
            for s in series:
                v = data.get((cat, s), 0.0)
                if v == 0:
                    continue
                y0, y1 = y_of(base), y_of(base + v)
                scene.rect(cx - bar_w * 0.42, y1, bar_w * 0.84, max(0.4, y0 - y1),
                           fill=colours[s], stroke="#FFFFFF", sw=0.4, layer="data",
                           eid=f"bar-{cat}-{s}",
                           meta={"role": "data", "x": cat, "series": s, "value": v})
                base += v
        else:
            for si, s in enumerate(series):
                v = data.get((cat, s), 0.0)
                if len(series) == 1:
                    x0 = cx - bar_w / 2
                else:
                    x0 = cx - (bar_w * len(series)) / 2 + si * bar_w
                y0, y1 = y_of(0.0), y_of(v)
                scene.rect(x0, min(y0, y1), bar_w, max(0.4, abs(y0 - y1)),
                           fill=colours[s], stroke="#FFFFFF", sw=0.4, layer="data",
                           eid=f"bar-{cat}-{s}",
                           meta={"role": "data", "x": cat, "series": s, "value": v})
                if (cat, s) in errors:
                    err = errors[(cat, s)]
                    ytop, ybot = y_of(v + err), y_of(max(v - err, v_lo))
                    xm = x0 + bar_w / 2
                    scene.polyline([(xm, ytop), (xm, ybot)], stroke=AXIS, sw=0.6,
                                   layer="errorbars", eid=f"err-{cat}-{s}")
                    for yy in (ytop, ybot):
                        scene.polyline([(xm - 2.2, yy), (xm + 2.2, yy)], stroke=AXIS,
                                       sw=0.6, layer="errorbars",
                                       eid=f"err-cap-{cat}-{s}-{yy:.1f}")

    if kind in ("line", "scatter"):
        for s in series:
            pts = []
            for ci, cat in enumerate(categories):
                if (cat, s) not in data:
                    continue
                cx = left + slot * (ci + 0.5)
                pts.append((cx, y_of(data[(cat, s)])))
            if kind == "line" and len(pts) > 1:
                scene.polyline(pts, stroke=colours[s], sw=1.2, layer="data",
                               eid=f"line-{s}")
            for i, (px, py) in enumerate(pts):
                scene.ellipse(px, py, 1.9, 1.9, fill=colours[s], stroke="#FFFFFF",
                              sw=0.5, layer="data", eid=f"pt-{s}-{i}",
                              meta={"role": "data", "series": s,
                                    "x": categories[i] if i < len(categories) else ""})
            if (categories[0], s) in errors:
                for i, (px, py) in enumerate(pts):
                    err = errors.get((categories[i], s))
                    if not err:
                        continue
                    scene.polyline([(px, y_of(data[(categories[i], s)] + err)),
                                    (px, y_of(data[(categories[i], s)] - err))],
                                   stroke=colours[s], sw=0.6, layer="errorbars",
                                   eid=f"err-{s}-{i}")

    # Axis titles and unit.
    scene.text(left, top + plot_h + 11.5, chart.get("x_label", ""),
               size=float(style.get("axis_label_size", 6.2)), anchor="start",
               va="top", fill=TEXT, layer="labels", eid="xlabel")
    unit = chart.get("unit") or ""
    y_label = chart.get("y_label", "")
    y_text = f"{y_label} ({unit})" if y_label and unit else (y_label or unit)
    if y_text:
        scene.text(4, top + plot_h / 2, y_text, size=float(style.get("axis_label_size", 6.2)),
                   anchor="middle", va="middle", fill=TEXT, layer="labels",
                   eid="ylabel", rotate=-90)

    # Legend: one entry per series, colours taken from the same dict as the marks.
    if len(series) > 1 or (series and series[0] != "__single__"):
        lx = left
        ly = top - 7
        for s in series:
            scene.rect(lx, ly - 2.4, 5.4, 4.8, fill=colours[s], stroke="none", sw=0,
                       layer="legend", eid=f"legend-swatch-{s}",
                       meta={"role": "legend", "series": s, "color": colours[s]})
            tw = measure(s, float(style.get("legend_size", 5.8)))[0]
            scene.text(lx + 7.4, ly, s, size=float(style.get("legend_size", 5.8)),
                       anchor="start", va="middle", fill=TEXT, layer="legend",
                       eid=f"legend-label-{s}")
            lx += 7.4 + tw + 9

    if chart.get("panel"):
        scene.text(1, top - 8, chart["panel"], size=float(style.get("panel_size", 9)),
                   anchor="start", va="baseline", weight="bold", fill=TEXT,
                   layer="labels", eid="panel-label")
    if chart.get("note"):
        scene.text(left, page_h - 4, chart["note"],
                   size=float(style.get("note_size", 5.0)), anchor="start",
                   va="baseline", fill=MUTED, layer="labels", eid="note")

    mapping = {
        "x_field": x_field, "series_field": series_field,
        "value_field": value_field, "error_field": err_field,
        "categories": categories, "series": series,
        "colors": colours,
        "values": [{"x": x, "series": s, "value": v,
                    "error": errors.get((x, s))} for (x, s), v in data.items()],
        "unit": unit,
    }
    return scene, mapping
