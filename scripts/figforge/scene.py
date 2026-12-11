"""Vector scene model shared by the SVG writer and the matplotlib exporter.

Design notes
------------
* All geometry is stored in PostScript points (1 pt = 1/72 in). Millimetres are
  converted once at the boundary, so a 180 mm canvas is 510.24 pt wide.
* Y grows downwards (SVG convention). The matplotlib backend inverts the axis,
  so both backends read the same coordinates without a per-backend transform.
* Text is always emitted as real text (``<text>`` in SVG, ``Text`` artists in
  PDF), never converted to outlines, so the source stays editable.
* Nothing here is random or time dependent: identical input gives byte-identical
  SVG output, which the audit step relies on for reproducibility claims.
"""

from __future__ import annotations

import hashlib
import json
import math

PT_PER_MM = 72.0 / 25.4

# Journal-safe sans stack. Arial/Helvetica first because most publishers require
# them; the fallbacks keep rendering correct on Linux images that only ship
# DejaVu. ``resolve_font`` reports which face is actually used.
FONT_STACK = ("Arial", "Helvetica", "Liberation Sans", "Nimbus Sans", "DejaVu Sans")

_CJK_RANGES = (
    (0x2E80, 0x9FFF),
    (0x3000, 0x303F),
    (0xF900, 0xFAFF),
    (0xFF00, 0xFFEF),
)

_measure_cache: dict = {}
_available_stack: list[str] | None = None


def available_stack() -> list[str]:
    """Font families from FONT_STACK that this machine actually has."""
    global _available_stack
    if _available_stack is None:
        try:
            import logging

            from matplotlib import font_manager

            logging.getLogger("matplotlib.font_manager").setLevel(logging.ERROR)
            names = {f.name for f in font_manager.fontManager.ttflist}
            stack = [name for name in FONT_STACK if name in names]
            _available_stack = stack or ["DejaVu Sans"]
        except Exception:
            _available_stack = ["DejaVu Sans"]
    return _available_stack


def mm(value: float) -> float:
    """Millimetres to points."""
    return float(value) * PT_PER_MM


def is_cjk(ch: str) -> bool:
    code = ord(ch)
    for lo, hi in _CJK_RANGES:
        if lo <= code <= hi:
            return True
    return False


def measure(text: str, size: float, weight: str = "normal") -> tuple[float, float]:
    """Return (advance width, cap height) in points.

    Uses matplotlib's font machinery when a Latin-only string is measured, and a
    per-character advance model for CJK or when the font engine is unavailable.
    The model is deliberately conservative (slightly wide) so that overflow
    checks fail early rather than letting text collide in print.
    """
    key = (text, round(size, 3), weight)
    cached = _measure_cache.get(key)
    if cached is not None:
        return cached

    heuristic = 0.0
    has_cjk = False
    for ch in text:
        if is_cjk(ch):
            has_cjk = True
            heuristic += size * 1.02
        elif ch in "ilj|!.,:;'`":
            heuristic += size * 0.30
        elif ch in "mwMW@%":
            heuristic += size * 0.85
        elif ch == " ":
            heuristic += size * 0.28
        elif ch.isupper() or ch.isdigit():
            heuristic += size * 0.62
        else:
            heuristic += size * 0.54
    if weight in ("bold", "semibold"):
        heuristic *= 1.06

    width = heuristic
    if not has_cjk:
        try:
            from matplotlib.font_manager import FontProperties
            from matplotlib.textpath import TextPath

            fp = FontProperties(family=available_stack(), weight=weight, size=size)
            bb = TextPath((0, 0), text, prop=fp, usetex=False).get_extents()
            if bb.width > 0.25 * size * max(1, len(text.strip())):
                # TextPath ignores trailing spaces; only trust it on wide enough
                # strings and always keep the conservative estimate as a floor.
                width = max(bb.width * 1.02, heuristic * 0.86)
        except Exception:
            pass

    result = (float(width), float(size) * 0.72)
    _measure_cache[key] = result
    return result


def wrap(text: str, size: float, max_width: float, weight: str = "normal") -> list[str]:
    """Greedy wrap on spaces; CJK is wrapped per character when needed."""
    if not text:
        return [""]
    if measure(text, size, weight)[0] <= max_width:
        return [text]
    words = text.split(" ")
    lines: list[str] = []
    current = ""
    for word in words:
        candidate = word if not current else current + " " + word
        if measure(candidate, size, weight)[0] <= max_width:
            current = candidate
            continue
        if current:
            lines.append(current)
        if measure(word, size, weight)[0] <= max_width:
            current = word
            continue
        # A single over-long token: split it, character by character.
        chunk = ""
        for ch in word:
            if measure(chunk + ch, size, weight)[0] > max_width and chunk:
                lines.append(chunk)
                chunk = ch
            else:
                chunk += ch
        current = chunk
    if current:
        lines.append(current)
    return lines or [""]


class Scene:
    """An ordered collection of layered primitives."""

    def __init__(self, width_mm: float = 180.0, height_mm: float | None = None,
                 title: str = "", meta: dict | None = None):
        self.w = mm(width_mm)
        self.h = mm(height_mm) if height_mm else None
        self.title = title
        self.meta = dict(meta or {})
        self.items: list[dict] = []
        self._layer_order: list[str] = []
        self._layer_label: dict[str, str] = {}

    # ---------------------------------------------------------------- layers
    def layer(self, lid: str, label: str | None = None) -> str:
        if lid not in self._layer_label:
            self._layer_order.append(lid)
            self._layer_label[lid] = label or lid
        elif label and self._layer_label[lid] == lid:
            self._layer_label[lid] = label
        return lid

    # ------------------------------------------------------------ primitives
    def _add(self, item: dict) -> dict:
        item.setdefault("layer", "figure")
        item.setdefault("opacity", 1.0)
        self.layer(item["layer"])
        self.items.append(item)
        return item

    def rect(self, x, y, w, h, fill="none", stroke="none", sw=0.8, rx=0.0,
             dash=None, layer="figure", eid=None, meta=None) -> dict:
        return self._add(dict(kind="rect", x=x, y=y, w=w, h=h, rx=rx, fill=fill,
                              stroke=stroke, sw=sw, dash=dash, layer=layer,
                              eid=eid, meta=meta))

    def ellipse(self, cx, cy, rx, ry, fill="none", stroke="none", sw=0.8,
                dash=None, layer="figure", eid=None, meta=None) -> dict:
        return self._add(dict(kind="ellipse", cx=cx, cy=cy, rx=rx, ry=ry,
                              fill=fill, stroke=stroke, sw=sw, dash=dash,
                              layer=layer, eid=eid, meta=meta))

    def polygon(self, points, fill="#000000", stroke="none", sw=0.6, layer="figure",
                eid=None, meta=None) -> dict:
        return self._add(dict(kind="polygon", points=[tuple(p) for p in points],
                              fill=fill, stroke=stroke, sw=sw, layer=layer,
                              eid=eid, meta=meta))

    def polyline(self, points, stroke="#000000", sw=0.8, dash=None, layer="figure",
                 eid=None, meta=None, arrow="none") -> dict:
        return self._add(dict(kind="polyline", points=[tuple(p) for p in points],
                              stroke=stroke, sw=sw, dash=dash, layer=layer,
                              eid=eid, meta=meta, arrow=arrow))

    def path(self, d, fill="none", stroke="#000000", sw=0.8, dash=None,
             layer="figure", eid=None, meta=None, arrow="none") -> dict:
        return self._add(dict(kind="path", d=d, fill=fill, stroke=stroke, sw=sw,
                              dash=dash, layer=layer, eid=eid, meta=meta,
                              arrow=arrow))

    def text(self, x, y, s, size=7.0, anchor="start", va="baseline",
             weight="normal", italic=False, fill="#000000", layer="labels",
             eid=None, meta=None, rotate=None) -> dict:
        return self._add(dict(kind="text", x=x, y=y, s=str(s), size=size,
                              anchor=anchor, va=va, weight=weight, italic=italic,
                              fill=fill, layer=layer, eid=eid, meta=meta,
                              rotate=rotate))

    # -------------------------------------------------------------- geometry
    def bbox(self, item: dict) -> tuple[float, float, float, float]:
        kind = item["kind"]
        if kind == "rect":
            return (item["x"], item["y"], item["x"] + item["w"], item["y"] + item["h"])
        if kind == "ellipse":
            return (item["cx"] - item["rx"], item["cy"] - item["ry"],
                    item["cx"] + item["rx"], item["cy"] + item["ry"])
        if kind in ("polygon", "polyline"):
            xs = [p[0] for p in item["points"]]
            ys = [p[1] for p in item["points"]]
            return (min(xs), min(ys), max(xs), max(ys))
        if kind == "path":
            return _path_bbox(item["d"])
        if kind == "text":
            tw, th = measure(item["s"], item["size"], item["weight"])
            x, y = item["x"], item["y"]
            if item["anchor"] == "middle":
                x0 = x - tw / 2
            elif item["anchor"] == "end":
                x0 = x - tw
            else:
                x0 = x
            if item["va"] == "middle":
                y0 = y - th / 2
            elif item["va"] == "top":
                y0 = y
            else:
                y0 = y - th
            box = (x0, y0, x0 + tw, y0 + th)
            if item.get("rotate"):
                ang = math.radians(item["rotate"])
                ca, sa = math.cos(ang), math.sin(ang)
                corners = [(box[0], box[1]), (box[2], box[1]),
                           (box[2], box[3]), (box[0], box[3])]
                rotated = [((px - x) * ca - (py - y) * sa + x,
                            (px - x) * sa + (py - y) * ca + y) for px, py in corners]
                return (min(p[0] for p in rotated), min(p[1] for p in rotated),
                        max(p[0] for p in rotated), max(p[1] for p in rotated))
            return box
        return (0.0, 0.0, 0.0, 0.0)

    def content_bbox(self) -> tuple[float, float, float, float]:
        boxes = [self.bbox(i) for i in self.items if i["kind"] != "text" or i["s"].strip()]
        if not boxes:
            return (0.0, 0.0, self.w, self.h or mm(100))
        return (min(b[0] for b in boxes), min(b[1] for b in boxes),
                max(b[2] for b in boxes), max(b[3] for b in boxes))

    def finalize(self, margin: float = 0.0, min_height_mm: float = 0.0) -> None:
        if self.h is None:
            bottom = self.content_bbox()[3] + margin
            self.h = max(bottom, mm(min_height_mm))

    # ------------------------------------------------------------ composition
    def translate(self, dx: float, dy: float) -> None:
        for item in self.items:
            kind = item["kind"]
            if kind == "rect":
                item["x"] += dx
                item["y"] += dy
            elif kind == "ellipse":
                item["cx"] += dx
                item["cy"] += dy
            elif kind in ("polygon", "polyline"):
                item["points"] = [(x + dx, y + dy) for x, y in item["points"]]
            elif kind == "path":
                item["d"] = _translate_path(item["d"], dx, dy)
            elif kind == "text":
                item["x"] += dx
                item["y"] += dy

    def blit(self, other: "Scene", dx: float = 0.0, dy: float = 0.0,
             prefix: str | None = None) -> None:
        """Copy another scene's primitives in at an offset (panel composition)."""
        for lid, label in zip(other._layer_order, [other._layer_label[i] for i in other._layer_order]):
            self.layer(lid, label)
        for item in other.items:
            copy = dict(item)
            copy["points"] = list(item.get("points") or [])
            if prefix and copy.get("eid"):
                copy["eid"] = f"{prefix}-{copy['eid']}"
            if copy["kind"] == "rect":
                copy["x"] += dx
                copy["y"] += dy
            elif copy["kind"] == "ellipse":
                copy["cx"] += dx
                copy["cy"] += dy
            elif copy["kind"] in ("polygon", "polyline"):
                copy["points"] = [(x + dx, y + dy) for x, y in copy["points"]]
            elif copy["kind"] == "path":
                copy["d"] = _translate_path(copy["d"], dx, dy)
            elif copy["kind"] == "text":
                copy["x"] += dx
                copy["y"] += dy
            self.items.append(copy)

    # ---------------------------------------------------------------- output
    def to_svg(self) -> str:
        return _svg(self)


def _fmt(v: float) -> str:
    return f"{v:.2f}".rstrip("0").rstrip(".")


def _esc(text: str) -> str:
    return (str(text).replace("&", "&amp;").replace("<", "&lt;")
            .replace(">", "&gt;").replace('"', "&quot;"))


def _translate_path(d: str, dx: float, dy: float) -> str:
    """Shift every coordinate pair in a simple M/L/C/Z path string."""
    tokens = _bezier_tokens(d)
    out: list[str] = []
    buffer: list[float] = []
    for token in tokens:
        if token in "MCLZmc":
            if buffer:
                out.extend(_flush_nums(buffer, dx, dy))
                buffer = []
            out.append(token)
        else:
            buffer.append(float(token))
    if buffer:
        out.extend(_flush_nums(buffer, dx, dy))
    return " ".join(out)


def _flush_nums(values: list[float], dx: float, dy: float) -> list[str]:
    result = []
    for i in range(0, len(values) - 1, 2):
        result.append(_fmt(values[i] + dx))
        result.append(_fmt(values[i + 1] + dy))
    return result


def _path_bbox(d: str) -> tuple[float, float, float, float]:
    nums = []
    token = ""
    for ch in d + " ":
        if ch.isdigit() or ch in ".-":
            token += ch
        else:
            if token:
                try:
                    nums.append(float(token))
                except ValueError:
                    pass
                token = ""
    xs = nums[0::2]
    ys = nums[1::2]
    if not xs or not ys:
        return (0.0, 0.0, 0.0, 0.0)
    return (min(xs), min(ys), max(xs), max(ys))


def _svg_item(item: dict) -> str:
    kind = item["kind"]
    opacity = item.get("opacity", 1.0)
    attr_id = f' id="{_esc(item["eid"])}"' if item.get("eid") else ""
    data = ""
    if item.get("meta"):
        payload = json.dumps(item["meta"], ensure_ascii=False, sort_keys=True)
        data = f' data-meta="{_esc(payload)}"'
    if kind == "rect":
        rx = f' rx="{_fmt(item["rx"])}"' if item.get("rx") else ""
        dash = f' stroke-dasharray="{item["dash"]}"' if item.get("dash") else ""
        return (f'<rect{attr_id} x="{_fmt(item["x"])}" y="{_fmt(item["y"])}" '
                f'width="{_fmt(item["w"])}" height="{_fmt(item["h"])}"{rx} '
                f'fill="{item["fill"]}" stroke="{item["stroke"]}" '
                f'stroke-width="{_fmt(item["sw"])}"{dash} opacity="{opacity}"{data}/>')
    if kind == "ellipse":
        dash = f' stroke-dasharray="{item["dash"]}"' if item.get("dash") else ""
        return (f'<ellipse{attr_id} cx="{_fmt(item["cx"])}" cy="{_fmt(item["cy"])}" '
                f'rx="{_fmt(item["rx"])}" ry="{_fmt(item["ry"])}" fill="{item["fill"]}" '
                f'stroke="{item["stroke"]}" stroke-width="{_fmt(item["sw"])}"{dash} '
                f'opacity="{opacity}"{data}/>')
    if kind == "polygon":
        pts = " ".join(f"{_fmt(x)},{_fmt(y)}" for x, y in item["points"])
        return (f'<polygon{attr_id} points="{pts}" fill="{item["fill"]}" '
                f'stroke="{item["stroke"]}" stroke-width="{_fmt(item["sw"])}" '
                f'opacity="{opacity}"{data}/>')
    if kind == "polyline":
        pts = " ".join(f"{_fmt(x)},{_fmt(y)}" for x, y in item["points"])
        dash = f' stroke-dasharray="{item["dash"]}"' if item.get("dash") else ""
        return (f'<polyline{attr_id} points="{pts}" fill="none" stroke="{item["stroke"]}" '
                f'stroke-width="{_fmt(item["sw"])}" stroke-linejoin="round" '
                f'stroke-linecap="round"{dash} opacity="{opacity}"{data}/>')
    if kind == "path":
        dash = f' stroke-dasharray="{item["dash"]}"' if item.get("dash") else ""
        return (f'<path{attr_id} d="{item["d"]}" fill="{item["fill"]}" '
                f'stroke="{item["stroke"]}" stroke-width="{_fmt(item["sw"])}" '
                f'stroke-linejoin="round" stroke-linecap="round"{dash} '
                f'opacity="{opacity}"{data}/>')
    if kind == "text":
        style = ' font-style="italic"' if item.get("italic") else ""
        weight = ' font-weight="bold"' if item.get("weight") == "bold" else ""
        anchor = {"start": "start", "middle": "middle", "end": "end"}[item["anchor"]]
        baseline = {"baseline": "auto", "middle": "central", "top": "hanging"}[item["va"]]
        rot = (f' transform="rotate({_fmt(item["rotate"])} {_fmt(item["x"])} '
               f'{_fmt(item["y"])})"') if item.get("rotate") else ""
        return (f'<text{attr_id} x="{_fmt(item["x"])}" y="{_fmt(item["y"])}" '
                f'font-family="{", ".join(FONT_STACK)}" font-size="{_fmt(item["size"])}"'
                f'{weight}{style} fill="{item["fill"]}" text-anchor="{anchor}" '
                f'dominant-baseline="{baseline}"{rot} opacity="{opacity}"{data}>'
                f'{_esc(item["s"])}</text>')
    return ""


def _svg(scene: Scene) -> str:
    scene.finalize()
    w, h = scene.w, scene.h
    head = (
        f'<svg xmlns="http://www.w3.org/2000/svg" version="1.1" '
        f'width="{_fmt(w / PT_PER_MM)}mm" height="{_fmt(h / PT_PER_MM)}mm" '
        f'viewBox="0 0 {_fmt(w)} {_fmt(h)}">\n'
        f'<title>{_esc(scene.title)}</title>\n'
        f'<desc>{_esc(scene.meta.get("desc", ""))}</desc>\n'
    )
    payload = json.dumps(scene.meta, ensure_ascii=False, sort_keys=True)
    body = [f"<metadata>{_esc(payload)}</metadata>"]
    for lid in scene._layer_order:
        label = scene._layer_label.get(lid, lid)
        body.append(f'<g id="layer-{_esc(lid)}" inkscape:groupmode="layer" '
                    f'inkscape:label="{_esc(label)}" '
                    f'xmlns:inkscape="http://www.inkscape.org/namespaces/inkscape">')
        for item in scene.items:
            if item["layer"] == lid:
                body.append(_svg_item(item))
        body.append("</g>")
    return head + "\n".join(body) + "\n</svg>\n"


# --------------------------------------------------------------------------
# matplotlib backend (PDF / PNG / TIFF)
# --------------------------------------------------------------------------
def render_raster_or_pdf(scene: Scene, path: str, dpi: int = 600,
                         fmt: str | None = None) -> dict:
    """Render the scene with matplotlib.

    Returns a dict describing the produced file (format, pixel size, dpi).
    """
    import matplotlib

    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    from matplotlib.path import Path
    from matplotlib.patches import Ellipse, Polygon, Rectangle, PathPatch

    matplotlib.rcParams["pdf.fonttype"] = 42   # embed TrueType, text stays text
    matplotlib.rcParams["ps.fonttype"] = 42
    matplotlib.rcParams["font.family"] = "sans-serif"
    matplotlib.rcParams["font.sans-serif"] = available_stack()
    matplotlib.rcParams["svg.fonttype"] = "none"

    scene.finalize()
    fig = plt.figure(figsize=(scene.w / 72.0, scene.h / 72.0))
    ax = fig.add_axes([0, 0, 1, 1])
    ax.set_xlim(0, scene.w)
    ax.set_ylim(scene.h, 0)
    ax.set_axis_off()

    for item in scene.items:
        kind = item["kind"]
        alpha = item.get("opacity", 1.0)
        if kind == "rect":
            ax.add_patch(Rectangle((item["x"], item["y"]), item["w"], item["h"],
                                   facecolor=item["fill"], edgecolor=item["stroke"],
                                   linewidth=item["sw"], alpha=alpha,
                                   joinstyle="round",
                                   linestyle=_dash_tuple(item.get("dash"))))
        elif kind == "ellipse":
            ax.add_patch(Ellipse((item["cx"], item["cy"]), 2 * item["rx"], 2 * item["ry"],
                                 facecolor=item["fill"], edgecolor=item["stroke"],
                                 linewidth=item["sw"], alpha=alpha,
                                 linestyle=_dash_tuple(item.get("dash"))))
        elif kind == "polygon":
            ax.add_patch(Polygon(item["points"], closed=True, facecolor=item["fill"],
                                 edgecolor=item["stroke"], linewidth=item["sw"],
                                 alpha=alpha))
        elif kind == "polyline":
            xs = [p[0] for p in item["points"]]
            ys = [p[1] for p in item["points"]]
            ax.plot(xs, ys, color=item["stroke"], linewidth=item["sw"], alpha=alpha,
                    solid_capstyle="round", solid_joinstyle="round",
                    linestyle=_dash_tuple(item.get("dash")))
        elif kind == "path":
            path_obj = Path(_bezier_vertices(item["d"]), _bezier_codes(item["d"]))
            ax.add_patch(PathPatch(path_obj, facecolor=item["fill"],
                                   edgecolor=item["stroke"], linewidth=item["sw"],
                                   alpha=alpha,
                                   linestyle=_dash_tuple(item.get("dash"))))
        elif kind == "text":
            ha = {"start": "left", "middle": "center", "end": "right"}[item["anchor"]]
            va = {"baseline": "baseline", "middle": "center", "top": "top"}[item["va"]]
            ax.text(item["x"], item["y"], item["s"], fontsize=item["size"],
                    ha=ha, va=va, color=item["fill"],
                    fontweight="bold" if item["weight"] == "bold" else "normal",
                    fontstyle="italic" if item.get("italic") else "normal",
                    rotation=item.get("rotate") or 0, alpha=alpha)

    out = {"path": path, "format": fmt or path.rsplit(".", 1)[-1].lower()}
    kwargs = dict(facecolor="white", edgecolor="none", dpi=dpi)
    if out["format"] in ("pdf", "svg"):
        kwargs.pop("dpi")
        fig.savefig(path, format=out["format"], facecolor="white",
                    metadata={"Title": scene.title,
                              "Subject": "figure generated by figforge",
                              "Creator": "figforge", "Producer": "matplotlib"})
    else:
        fig.savefig(path, format=out["format"], **kwargs)
    out["pixel_size"] = [int(round(scene.w / 72.0 * dpi)),
                         int(round(scene.h / 72.0 * dpi))]
    out["dpi"] = dpi
    out["size_pt"] = [round(scene.w, 2), round(scene.h, 2)]
    plt.close(fig)
    return out


def _dash_tuple(dash):
    if not dash:
        return "solid"
    try:
        parts = [float(x) for x in str(dash).replace(",", " ").split()]
        if parts:
            return (0, tuple(parts * 2 if len(parts) == 1 else parts))
    except ValueError:
        pass
    return "dashed"


def _bezier_tokens(d: str) -> list[str]:
    tokens: list[str] = []
    token = ""
    for ch in d.replace(",", " "):
        if ch in "MCLZmc" or ch.isspace():
            if token:
                tokens.append(token)
                token = ""
            if ch.strip():
                tokens.append(ch)
        else:
            token += ch
    if token:
        tokens.append(token)
    return tokens


def _bezier_vertices(d: str) -> list[tuple[float, float]]:
    nums = [float(t) for t in _bezier_tokens(d) if t not in "MCLZmc"]
    return [(nums[i], nums[i + 1]) for i in range(0, len(nums) - 1, 2)]


def _bezier_codes(d: str) -> list[int]:
    from matplotlib.path import Path

    codes: list[int] = []
    pending: list[str] = []
    for token in _bezier_tokens(d):
        if token in "MCLZmc":
            pending.append(token)
        else:
            pending.append("n")
    idx = 0
    for token in pending:
        if token == "n":
            continue
        if token == "M":
            codes.append(Path.MOVETO)
            idx += 1
        elif token == "L":
            codes.append(Path.LINETO)
            idx += 1
        elif token == "C":
            codes.extend([Path.CURVE4, Path.CURVE4, Path.CURVE4])
            idx += 3
        elif token == "Z":
            codes.append(Path.CLOSEPOLY)
    return codes


def save_vector_or_raster(scene: Scene, path: str, dpi: int = 600,
                          fmt: str | None = None) -> dict:
    """Render with matplotlib, falling back to cairosvg when it is unavailable.

    The fallback keeps PNG/PDF delivery possible on minimal images. cairosvg
    converts text to outlines in PDF, so the audit will report the missing
    embedded font streams; that is the honest outcome rather than a silent
    downgrade.
    """
    try:
        return render_raster_or_pdf(scene, path, dpi=dpi, fmt=fmt)
    except Exception as first:
        fmt = (fmt or path.rsplit(".", 1)[-1]).lower()
        if fmt not in ("png", "pdf"):
            raise
        try:
            import cairosvg
        except Exception:
            raise first
        scene.finalize()
        svg = scene.to_svg()
        if fmt == "png":
            cairosvg.svg2png(bytestring=svg.encode("utf-8"), write_to=path,
                             output_width=int(round(scene.w / 72.0 * dpi)))
        else:
            cairosvg.svg2pdf(bytestring=svg.encode("utf-8"), write_to=path)
        return {"path": path, "format": fmt, "backend": "cairosvg",
                "dpi": dpi, "fallback": str(first)[:200],
                "size_pt": [round(scene.w, 2), round(scene.h, 2)]}


def resolve_font() -> dict:
    """Report which family in the stack is actually available."""
    try:
        from matplotlib import font_manager

        available = {f.name for f in font_manager.fontManager.ttflist}
        for name in FONT_STACK:
            if name in available:
                return {"requested": name, "resolved": name, "available": True,
                        "stack": list(FONT_STACK)}
        fallback = font_manager.findfont(font_manager.FontProperties(
            family=available_stack()))
        return {"requested": FONT_STACK[0], "resolved": fallback, "available": False,
                "stack": list(FONT_STACK)}
    except Exception as exc:  # pragma: no cover - depends on the image
        return {"requested": FONT_STACK[0], "resolved": None, "available": False,
                "stack": list(FONT_STACK), "error": str(exc)}


def sha256(path: str) -> str:
    digest = hashlib.sha256()
    with open(path, "rb") as fh:
        for chunk in iter(lambda: fh.read(65536), b""):
            digest.update(chunk)
    return digest.hexdigest()
