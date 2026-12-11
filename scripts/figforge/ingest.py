"""Case ingestion: locate sources, build a drafting skeleton, apply edits.

The draft command does not decide the figure. It extracts *candidates* with file
and line locators so the authoring agent can verify each one instead of re-reading
a long PDF, and writes a spec skeleton whose unknown fields are marked TODO.
"""

from __future__ import annotations

import json
import os
import re

from . import audit
from .graph import VERB_MAP, canonical_kind

TEXT_SUFFIXES = {".txt", ".md", ".markdown", ".csv", ".tsv", ".json", ".yaml",
                 ".yml", ".tex", ".xml", ".html", ".pdf", ".srt"}

MATERIAL_KEYS = ("materials", "inputs", "files", "sources", "attachments",
                 "resources", "documents", "figures", "data")

LATIN_ENTITY = re.compile(r"\b(?:[A-Za-z]{1,4}[-/]?\d+[A-Za-z]*|[A-Z]{2,}[A-Za-z0-9-]*|"
                          r"[A-Z][a-z]+[A-Z][A-Za-z0-9-]*|[A-Za-z]+R)\b")
TRIPLE = re.compile(
    r"([A-Za-z0-9][A-Za-z0-9\-/\.\+]{1,24})\s+"
    r"(activates|activate|promotes|promote|induces|induce|enhances|enhance|"
    r"upregulates|up-regulates|increases|inhibits|inhibit|suppresses|suppress|"
    r"represses|repress|downregulates|blocks|block|reduces|reduce|binds|binds to|"
    r"interacts with|associates with|catalyzes|catalyses|phosphorylates|cleaves|"
    r"leads to|produces|yields|converts|drives|prevents)\s+"
    r"([A-Za-z0-9][A-Za-z0-9\-/\.\+]{1,24})", re.I)

STOPWORDS = {
    "the", "and", "for", "with", "from", "that", "this", "was", "were", "are",
    "figure", "fig", "table", "data", "using", "used", "results", "study", "we",
    "a", "an", "of", "in", "on", "to", "by", "as", "at", "is", "be", "it",
    "however", "therefore", "thus", "these", "those", "all", "both", "each",
}


def read_case(path: str | None) -> dict:
    if not path or not os.path.exists(path):
        return {}
    try:
        with open(path, "r", encoding="utf-8", errors="replace") as fh:
            payload = json.load(fh)
        return payload if isinstance(payload, dict) else {"case": payload}
    except (OSError, json.JSONDecodeError):
        return {}


def discover_inputs(root: str) -> list[str]:
    """All readable candidate sources under a directory."""
    found: list[str] = []
    skip_dirs = {".git", "__pycache__", "node_modules", ".venv", "venv", "output",
                 "outputs", "work"}
    for base, dirs, names in os.walk(root):
        dirs[:] = sorted(d for d in dirs if d not in skip_dirs)
        for name in sorted(names):
            suffix = os.path.splitext(name)[1].lower()
            if suffix in TEXT_SUFFIXES:
                found.append(os.path.join(base, name))
    return found


def _material_paths(case: dict, base_dir: str) -> list[str]:
    out: list[str] = []

    def walk(node):
        if isinstance(node, str):
            candidate = node if os.path.isabs(node) else os.path.join(base_dir, node)
            if os.path.exists(candidate):
                out.append(candidate)
        elif isinstance(node, dict):
            for key, value in node.items():
                if key.lower() in MATERIAL_KEYS or isinstance(value, (dict, list)):
                    walk(value)
                elif isinstance(value, str) and os.path.splitext(value)[1].lower() in TEXT_SUFFIXES:
                    walk(value)
        elif isinstance(node, list):
            for item in node:
                walk(item)

    walk(case)
    return out


def corpus_for_case(case: dict, case_path: str | None, spec: dict) -> dict:
    paths: list[str] = []
    base = os.path.dirname(os.path.abspath(case_path)) if case_path else os.getcwd()
    paths.extend(_material_paths(case, base))
    for extra in spec.get("source_paths") or []:
        candidate = extra if os.path.isabs(extra) else os.path.join(base, extra)
        if os.path.exists(candidate):
            paths.append(candidate)
    for default in ("/input", os.path.join(base, "materials"), os.path.join(base, "input")):
        if os.path.isdir(default):
            paths.extend(discover_inputs(default))
    if case_path and os.path.exists(case_path):
        paths.append(case_path)
    # Keep only text/PDF sources and drop the case file's own JSON noise from the
    # entity index while keeping it available for grounding.
    unique = []
    for path in paths:
        if path not in unique and os.path.isfile(path):
            unique.append(path)
    return audit.load_corpus(unique)


def _line_of(text: str, index: int) -> int:
    return text.count("\n", 0, index) + 1


def _excerpt(text: str, index: int, width: int = 90) -> str:
    start = max(0, index - width // 2)
    return re.sub(r"\s+", " ", text[start:start + width]).strip()


def draft_spec(case: dict, corpus: dict, files: list[str]) -> dict:
    """Spec skeleton plus verified candidates with locators."""
    title = ""
    if isinstance(case, dict):
        task = case.get("task")
        task_title = task.get("title") if isinstance(task, dict) else ""
        for candidate in (case.get("title"), task_title, case.get("case_id")):
            if isinstance(candidate, str) and candidate.strip():
                title = candidate.strip()
                break

    entity_hits: dict[str, dict] = {}
    triples: list[dict] = []
    verbs: dict[str, int] = {}

    for path, entry in (corpus.get("files") or {}).items():
        text = entry.get("text") or ""
        if not text:
            continue
        name = os.path.basename(path)
        for match in LATIN_ENTITY.finditer(text):
            token = match.group(0).strip(" .,;:()")
            if token.lower() in STOPWORDS or len(token) < 3:
                continue
            if token.isupper() and len(token) <= 2:
                continue
            record = entity_hits.setdefault(token, {"label": token, "count": 0, "locs": []})
            record["count"] += 1
            if len(record["locs"]) < 4:
                record["locs"].append({
                    "file": name, "line": _line_of(text, match.start()),
                    "excerpt": _excerpt(text, match.start())})
        for match in TRIPLE.finditer(text):
            verb = match.group(2).strip()
            src, dst = match.group(1).strip(), match.group(3).strip()
            if src.lower() in STOPWORDS or dst.lower() in STOPWORDS:
                continue
            triples.append({"src": src, "dst": dst, "verb": verb,
                            "kind": canonical_kind(verb),
                            "loc": {"file": name, "line": _line_of(text, match.start()),
                                    "excerpt": _excerpt(text, match.start())}})
            verbs[verb.lower()] = verbs.get(verb.lower(), 0) + 1

    ranked = sorted(entity_hits.values(), key=lambda r: (-r["count"], r["label"]))[:24]

    # Triple endpoints are entities too, even when they were not in the top-24
    # frequency list (e.g. a lower-case phenotype such as "proliferation").
    known = {r["label"].lower() for r in ranked}
    for triple in triples:
        for side in ("src", "dst"):
            label = triple[side]
            if label.lower() in known:
                continue
            ranked.append({"label": label, "count": 1, "locs": [triple["loc"]]})
            known.add(label.lower())

    nodes = []
    for record in ranked:
        loc = record["locs"][0]
        nodes.append({
            "id": re.sub(r"[^A-Za-z0-9]+", "_", record["label"]).strip("_").lower() or "node",
            "label": record["label"],
            "kind": "process",
            "source": f"{loc['file']}:L{loc['line']}",
            "quote": loc["excerpt"],
            "_review": "confirm the node type (process/molecule/phenotype/decision)",
        })

    skeleton = {
        "case_id": case.get("case_id") or case.get("id") or "unknown-case",
        "title": title or "TODO figure title",
        "figure": {"type": "mechanism"},
        "nodes": nodes,
        "edges": [{"src": re.sub(r"[^A-Za-z0-9]+", "_", t["src"]).strip("_").lower(),
                   "dst": re.sub(r"[^A-Za-z0-9]+", "_", t["dst"]).strip("_").lower(),
                   "verb": t["verb"], "kind": t["kind"],
                   "source": f"{t['loc']['file']}:L{t['loc']['line']}",
                   "quote": t["loc"]["excerpt"]} for t in triples[:24]],
        "legend": [],
        "source_paths": list(corpus.get("files", {})),
        "_status": "draft",
        "_review_required": True,
        "_candidates": {
            "entities": ranked,
            "triples": triples[:40],
            "verbs": sorted(verbs.items(), key=lambda kv: -kv[1])[:20],
            "note": "candidates are regex hits, not verified relations; confirm each "
                    "against the quoted line before rendering",
        },
    }
    contract = case.get("output_contract") or case.get("outputContract")
    if contract:
        skeleton["_output_contract"] = contract
    return skeleton


# ---------------------------------------------------------------------------
# Edits
# ---------------------------------------------------------------------------
def _find_node(spec: dict, node_id: str) -> dict | None:
    for node in spec.get("nodes", []) or []:
        if node.get("id") == node_id:
            return node
    return None


def apply_ops(spec: dict, ops: list[dict]) -> tuple[list[dict], dict, list[str]]:
    """Apply a list of edit operations to a copy of the spec."""
    current = json.loads(json.dumps(spec))
    applied: list[dict] = []
    problems: list[str] = []

    for op in ops:
        kind = (op.get("op") or op.get("op_type") or "").lower()
        try:
            if kind in ("relabel", "rename_label"):
                node = _find_node(current, op["id"])
                if not node:
                    problems.append(f"relabel: node '{op['id']}' not found")
                    continue
                before = node.get("label")
                node["label"] = str(op["label"])
                applied.append({"op": kind, "id": op["id"], "before": before,
                                "after": node["label"]})

            elif kind in ("retype_relation", "retype"):
                src, dst = op.get("src"), op.get("dst")
                kind_new = canonical_kind(op.get("kind") or op.get("verb") or "",
                                          default="activate")
                hit = None
                for edge in current.get("edges", []) or []:
                    if edge.get("src") == src and edge.get("dst") == dst:
                        hit = edge
                        break
                if not hit:
                    problems.append(f"retype: edge {src}->{dst} not found")
                    continue
                before = hit.get("kind")
                hit["kind"] = kind_new
                hit["verb"] = op.get("verb") or hit.get("verb")
                applied.append({"op": kind, "edge": f"{src}->{dst}", "before": before,
                                "after": kind_new})

            elif kind == "add_node":
                node = dict(op.get("node") or {})
                if not node.get("id"):
                    problems.append("add_node: missing id")
                    continue
                if _find_node(current, node["id"]):
                    problems.append(f"add_node: id '{node['id']}' already exists")
                    continue
                current.setdefault("nodes", []).append(node)
                applied.append({"op": kind, "id": node["id"], "after": node.get("label")})

            elif kind == "remove_node":
                node_id = op.get("id")
                before = len(current.get("nodes", []))
                current["nodes"] = [n for n in current.get("nodes", []) if n.get("id") != node_id]
                kept = []
                dropped = 0
                for edge in current.get("edges", []) or []:
                    if node_id in (edge.get("src"), edge.get("dst")):
                        dropped += 1
                    else:
                        kept.append(edge)
                current["edges"] = kept
                if len(current["nodes"]) == before:
                    problems.append(f"remove_node: id '{node_id}' not found")
                else:
                    applied.append({"op": kind, "id": node_id,
                                    "removed_edges": dropped})

            elif kind == "add_edge":
                edge = dict(op.get("edge") or {})
                edge.setdefault("kind", canonical_kind(edge.get("verb") or ""))
                missing = [e for e in (edge.get("src"), edge.get("dst"))
                           if not _find_node(current, str(e))]
                if missing:
                    problems.append(f"add_edge: unknown node(s) {missing}")
                    continue
                current.setdefault("edges", []).append(edge)
                applied.append({"op": kind, "edge": f"{edge['src']}->{edge['dst']}",
                                "after": edge.get("kind")})

            elif kind == "remove_edge":
                before = len(current.get("edges", []))
                current["edges"] = [e for e in current.get("edges", []) or []
                                    if not (e.get("src") == op.get("src")
                                            and e.get("dst") == op.get("dst"))]
                if len(current["edges"]) == before:
                    problems.append(f"remove_edge: {op.get('src')}->{op.get('dst')} not found")
                else:
                    applied.append({"op": kind, "edge": f"{op.get('src')}->{op.get('dst')}"})

            elif kind == "set":
                path = str(op.get("path") or "").split(".")
                if not path or not path[0]:
                    problems.append("set: missing path")
                    continue
                cursor = current
                for step in path[:-1]:
                    cursor = cursor.setdefault(step, {})
                before = cursor.get(path[-1])
                cursor[path[-1]] = op.get("value")
                applied.append({"op": kind, "path": op.get("path"),
                                "before": before, "after": op.get("value")})

            elif kind == "set_label":
                current["title"] = op.get("value", current.get("title"))
                applied.append({"op": kind, "after": current["title"]})

            else:
                problems.append(f"unsupported op '{kind}'")
        except KeyError as exc:
            problems.append(f"{kind}: missing field {exc}")

    current["_edit_history"] = applied
    return applied, current, problems


def ingest_svg(path: str, case_id: str | None = None) -> dict:
    """Turn an existing SVG figure into a spec skeleton that preserves geometry.

    This is the entry point for source-preserving edit: the import extracts
    ``<text>`` labels as nodes (with their positions and enclosing ``<rect>``
    sizes) and line/path elements as candidate relations. Direction and polarity
    are NOT inferred from the drawing -- every imported relation is marked
    ``kind: "modulate"`` with an explicit uncertainty note, so the agent must
    confirm each one against the source before publishing.

    Returns a spec. Unknown fields are left for the agent to fill; nothing is
    presented as a verified relation.
    """
    import xml.etree.ElementTree as ET

    try:
        with open(path, "r", encoding="utf-8", errors="replace") as fh:
            content = fh.read()
    except OSError as exc:
        return {"case_id": case_id or "svg-import", "title": "SVG import failed",
                "_ingested_from": path, "_error": str(exc), "nodes": [], "edges": []}

    try:
        root = ET.fromstring(content)
    except ET.ParseError as exc:
        return {"case_id": case_id or "svg-import", "title": "SVG parse failed",
                "_ingested_from": path, "_error": str(exc), "nodes": [], "edges": []}

    ns = "{http://www.w3.org/2000/svg}"

    def tag(elem):
        return elem.tag.replace(ns, "")

    def num(value, default=0.0):
        if value is None:
            return default
        first = str(value).strip().split(",")[0].strip()
        if not first:
            return default
        match = re.match(r"[+-]?\d*\.?\d+", first)
        return float(match.group(0)) if match else default

    def iter_text(node):
        if tag(node) == "text":
            yield node
        for child in node:
            yield from iter_text(child)

    # Canvas size from viewBox (user units == pt for our purposes).
    vb = root.get("viewBox")
    if vb:
        parts = [num(x) for x in vb.split()]
        vb_w, vb_h = (parts[2], parts[3]) if len(parts) >= 4 else (None, None)
    else:
        vb_w = num(root.get("width"))
        vb_h = num(root.get("height"))
    canvas_w, canvas_h = vb_w, vb_h

    # Shape containers: rect / ellipse / circle. Each becomes a node shell, and
    # text whose centre falls inside is assigned to the *smallest* containing
    # shell -- otherwise a large compartment rect swallows every node inside it.
    shapes = []
    for elem in root.iter():
        t = tag(elem)
        fill = elem.get("fill")
        stroke = elem.get("stroke")
        if t == "rect":
            sx, sy = num(elem.get("x")), num(elem.get("y"))
            sw, sh = num(elem.get("width")), num(elem.get("height"))
        elif t == "ellipse":
            cx, cy = num(elem.get("cx")), num(elem.get("cy"))
            rx, ry = num(elem.get("rx")), num(elem.get("ry"))
            sx, sy, sw, sh = cx - rx, cy - ry, 2 * rx, 2 * ry
        elif t == "circle":
            cx, cy = num(elem.get("cx")), num(elem.get("cy"))
            r = num(elem.get("r"))
            sx, sy, sw, sh = cx - r, cy - r, 2 * r, 2 * r
        else:
            continue
        if sw > 1 and sh > 1:
            shapes.append({"x": sx, "y": sy, "w": sw, "h": sh,
                           "fill": fill, "stroke": stroke, "kind": t})

    def shape_area(shape):
        return shape["w"] * shape["h"]

    canvas_area = (canvas_w or 0) * (canvas_h or 0)
    # Compartments are background panels, often full-width bands. Width is the
    # reliable cue: a short but full-width membrane band must still be a region,
    # not an entity. The area threshold only catches wide, tall panels.
    def is_region(shape):
        if canvas_w and shape["w"] >= 0.6 * canvas_w:
            return True
        return bool(canvas_area and shape_area(shape) > 0.25 * canvas_area)
    region_shapes = [s for s in shapes if is_region(s)]
    node_shapes = [s for s in shapes if s not in region_shapes]
    node_shapes.sort(key=shape_area)

    # Text labels.
    texts = []
    for elem in iter_text(root):
        s = "".join(elem.itertext()).strip()
        if not s:
            continue
        texts.append({"text": s, "x": num(elem.get("x")), "y": num(elem.get("y"))})

    def centre_in(text, shape):
        cx, cy = text["x"], text["y"]
        return (shape["x"] - 1 <= cx <= shape["x"] + shape["w"] + 1 and
                shape["y"] - 6 <= cy <= shape["y"] + shape["h"] + 1)

    # Assign each text to the smallest node shell that contains its centre.
    text_owner: dict[int, int | None] = {}
    for ti, text in enumerate(texts):
        owner = None
        for si, shape in enumerate(node_shapes):
            if centre_in(text, shape):
                owner = si
                break  # node_shapes is sorted ascending, so first is smallest
        text_owner[ti] = owner

    nodes = []
    used_ids: set[str] = set()

    def make_id(label: str) -> str:
        base = re.sub(r"[^A-Za-z0-9]+", "_", label).strip("_").lower() or "node"
        candidate, k = base, 2
        while candidate in used_ids:
            candidate = f"{base}_{k}"
            k += 1
        used_ids.add(candidate)
        return candidate

    shell_texts: dict[int, list] = {}
    for ti, text in enumerate(texts):
        if text_owner[ti] is not None:
            shell_texts.setdefault(text_owner[ti], []).append(ti)

    for si, member_idx in shell_texts.items():
        member_idx.sort(key=lambda ti: texts[ti]["y"])
        shape = node_shapes[si]
        label = texts[member_idx[0]]["text"]
        sub = " / ".join(texts[i]["text"] for i in member_idx[1:]) if len(member_idx) > 1 else ""
        node = {"id": make_id(label), "label": label,
                "kind": "molecule" if shape["kind"] in ("ellipse", "circle") else "process",
                "x": round(shape["x"], 2), "y": round(shape["y"], 2),
                "w": round(shape["w"], 2), "h": round(shape["h"], 2),
                "source": os.path.basename(path) + f" (imported {shape['kind']})"}
        if sub:
            node["sublabel"] = sub
        if shape["fill"] and shape["fill"] not in ("none", "transparent"):
            node["fill"] = shape["fill"]
        if shape["stroke"] and shape["stroke"] not in ("none", "transparent"):
            node["stroke"] = shape["stroke"]
        nodes.append(node)

    # Region titles: the topmost text inside each compartment, provided it is
    # not already the label of an entity node.
    region_titles: dict[int, int] = {}  # region_shape_index -> text_index
    for si, region in enumerate(region_shapes):
        inside = [(ti, t) for ti, t in enumerate(texts) if centre_in(t, region)]
        if not inside:
            continue
        inside.sort(key=lambda item: item[1]["y"])
        for ti, _t in inside:
            if text_owner.get(ti) is None:
                region_titles[si] = ti
                break

    # Text not inside any node shell becomes a standalone node, except region
    # titles and legend text. Short text near the bottom of the canvas is almost
    # always a legend entry or footnote, not an entity.
    legend_items = []
    bottom_threshold = (canvas_h or 0) * 0.8
    for ti, text in enumerate(texts):
        if text_owner[ti] is not None:
            continue
        if ti in region_titles.values():
            continue
        if canvas_h and text["y"] > bottom_threshold and len(text["text"]) <= 24:
            legend_items.append({"label": text["text"],
                                 "source": os.path.basename(path) + " (imported text)"})
            continue
        node = {"id": make_id(text["text"]), "label": text["text"],
                "kind": "process", "x": round(text["x"] - 40, 2),
                "y": round(text["y"] - 12, 2), "w": 80.0, "h": 24.0,
                "source": os.path.basename(path) + " (imported text)"}
        nodes.append(node)

    # Compartments become regions whose members are the nodes they contain.
    regions = []
    for si, region in enumerate(region_shapes):
        label = texts[region_titles[si]]["text"] if si in region_titles else ""
        members = [n["id"] for n in nodes
                   if (region["x"] <= n["x"] + n["w"] / 2 <= region["x"] + region["w"]
                       and region["y"] <= n["y"] + n["h"] / 2 <= region["y"] + region["h"])]
        regions.append({
            "id": make_id(label or "region"),
            "label": label, "members": members,
            "fill": region.get("fill") or "#F7F8FA",
            "stroke": region.get("stroke") or "#C9CED6",
            "source": os.path.basename(path) + " (imported rect)",
        })
    if not regions:
        regions = None

    # Candidate relations from line/polyline/path endpoints landing on nodes.
    def node_centre(node):
        return (node["x"] + node["w"] / 2, node["y"] + node["h"] / 2)

    def nearest_node(pt):
        best, best_d = None, None
        for node in nodes:
            cx, cy = node_centre(node)
            d = ((pt[0] - cx) ** 2 + (pt[1] - cy) ** 2) ** 0.5
            if best_d is None or d < best_d:
                best, best_d = node, d
        return best, best_d

    lines = []
    for elem in root.iter():
        t = tag(elem)
        pts = None
        if t == "line":
            pts = [(num(elem.get("x1")), num(elem.get("y1"))),
                   (num(elem.get("x2")), num(elem.get("y2")))]
        elif t == "polyline":
            raw = elem.get("points")
            if raw:
                nums_ = [num(x) for x in raw.replace(",", " ").split()]
                pts = [(nums_[i], nums_[i + 1]) for i in range(0, len(nums_) - 1, 2)]
        elif t == "path":
            raw = elem.get("d")
            if raw:
                pts = _path_endpoints(raw)
        if pts and len(pts) >= 2:
            lines.append(pts)

    edges = []
    for pts in lines:
        src_node, d0 = nearest_node(pts[0])
        dst_node, d1 = nearest_node(pts[-1])
        if not src_node or not dst_node or src_node["id"] == dst_node["id"]:
            continue
        if d0 is None or d1 is None or d0 > 60 or d1 > 60:
            continue
        edges.append({
            "src": src_node["id"], "dst": dst_node["id"],
            "kind": "modulate", "verb": "",
            "source": os.path.basename(path) + " (imported path)",
            "uncertain": True,
        })

    spec = {
        "case_id": case_id or "svg-import",
        "title": f"Imported from {os.path.basename(path)} (editing source-preserving)",
        "figure": {"type": "mechanism"},
        "nodes": nodes,
        "edges": edges,
        "legend": legend_items,
        "_ingested_from": path,
        "_svg_canvas_pt": [canvas_w, canvas_h],
        "_review_required": True,
        "_uncertainty": [
            "relation direction and polarity are NOT inferred from the drawing; "
            "every imported edge is 'modulate' and must be confirmed against the source",
            "nodes imported from shape/text geometry; labels may need editing",
            "legend text may be imported as nodes; move it to the legend field if needed",
        ],
    }
    if regions:
        spec["regions"] = regions
    return spec


def _path_endpoints(d: str) -> list[tuple[float, float]] | None:
    """First and last absolute coordinates of a simple M/L/C/Z path."""
    tokens = re.findall(r"[MLCZmlcz]|[-+]?\d*\.?\d+", d or "")
    nums: list[float] = []
    current = (0.0, 0.0)
    first = None
    points: list[tuple[float, float]] = []
    i = 0
    command = "M"
    while i < len(tokens):
        token = tokens[i]
        if token in "MLCZmlcz":
            command = token
            i += 1
            continue
        pair = []
        while i < len(tokens) and tokens[i] not in "MLCZmlcz" and len(pair) < 2:
            try:
                pair.append(float(tokens[i]))
            except ValueError:
                pass
            i += 1
        if len(pair) < 2:
            continue
        x, y = pair
        if command == "m":
            x, y = current[0] + x, current[1] + y
            command = "l"
        elif command == "l":
            x, y = current[0] + x, current[1] + y
        elif command == "L":
            pass
        elif command == "c":
            # relative cubic: skip two control pairs, take the endpoint
            x, y = current[0] + x, current[1] + y
        elif command == "C":
            pass
        if first is None:
            first = (x, y)
        current = (x, y)
        points.append((x, y))
    if first is None:
        return None
    return [first, current]


def demo_spec() -> dict:
    """Small synthetic mechanism used only as a labelled example."""
    return {
        "case_id": "demo-example",
        "title": "Synthetic example: signal-relay schematic (illustrative only)",
        "figure": {"type": "mechanism"},
        "nodes": [
            {"id": "ligand", "label": "Ligand", "kind": "molecule",
             "source": "example", "sublabel": "synthetic"},
            {"id": "receptor", "label": "Receptor", "kind": "process", "source": "example"},
            {"id": "kinase_a", "label": "Kinase A", "kind": "process", "source": "example"},
            {"id": "kinase_b", "label": "Kinase B", "kind": "process", "source": "example"},
            {"id": "inhibitor", "label": "Inhibitor X", "kind": "inhibitor",
             "source": "example"},
            {"id": "phenotype", "label": "Proliferation", "kind": "phenotype",
             "source": "example"},
        ],
        "edges": [
            {"src": "ligand", "dst": "receptor", "kind": "assoc", "source": "example"},
            {"src": "receptor", "dst": "kinase_a", "verb": "activates",
             "kind": "activate", "source": "example"},
            {"src": "kinase_a", "dst": "kinase_b", "verb": "activates",
             "kind": "activate", "source": "example"},
            {"src": "inhibitor", "dst": "kinase_a", "verb": "inhibits",
             "kind": "inhibit", "source": "example"},
            {"src": "kinase_b", "dst": "phenotype", "verb": "promotes",
             "kind": "activate", "source": "example"},
        ],
        "regions": [
            {"id": "extracellular", "label": "Extracellular", "members": ["ligand"],
             "fill": "#F4F7FA", "source": "example"},
            {"id": "intracellular", "label": "Intracellular",
             "members": ["receptor", "kinase_a", "kinase_b", "inhibitor", "phenotype"],
             "fill": "#FBFBF7", "source": "example"},
        ],
        "legend": [],
    }
