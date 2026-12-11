"""Relation grammar, layered layout, and node-link rendering.

The layout is deterministic: rank assignment by longest path, ordering by
barycentre sweeps, then coordinate assignment with size-aware spacing. Edges are
routed as orthogonal lanes in the gap between ranks, so arrow direction can be
read from the last segment and never passes through a node box.
"""

from __future__ import annotations

import math

from .scene import PT_PER_MM, Scene, measure, mm, wrap

# ---------------------------------------------------------------------------
# Relation grammar
# ---------------------------------------------------------------------------
# Canonical semantics. ``head`` decides the marker drawn at the target:
#   triangle  activation / flow / temporal progression
#   bar       inhibition or repression (blunt end, SBGN style)
#   circle    catalysis (open circle plus arrow)
#   none      association, binding, co-localisation
# ``directed`` decides whether the relation constrains vertical order.
KINDS = {
    "activate":  {"label": "activation",      "head": "triangle", "directed": True,  "dash": None},
    "inhibit":   {"label": "inhibition",      "head": "bar",      "directed": True,  "dash": None},
    "catalyze":  {"label": "catalysis",       "head": "circle",   "directed": True,  "dash": None},
    "flow":      {"label": "process flow",    "head": "triangle", "directed": True,  "dash": None},
    "temporal":  {"label": "temporal order",  "head": "triangle", "directed": True,  "dash": None},
    "assoc":     {"label": "association",     "head": "none",     "directed": False, "dash": "3 2"},
    "contain":   {"label": "containment",     "head": "none",     "directed": False, "dash": None},
    "inhibit_indirect": {"label": "indirect inhibition", "head": "bar",
                         "directed": True, "dash": "4 2"},
    "activate_indirect": {"label": "indirect activation", "head": "triangle",
                          "directed": True, "dash": "4 2"},
    "modulate":  {"label": "modulation",      "head": "circle",   "directed": True,  "dash": "4 2"},
}

VERB_MAP = {
    # English
    "activate": "activate", "activates": "activate", "activated": "activate",
    "promote": "activate", "promotes": "activate", "promoted": "activate",
    "induce": "activate", "induces": "activate", "induced": "activate",
    "enhance": "activate", "enhances": "activate", "upregulate": "activate",
    "upregulates": "activate", "up-regulated": "activate", "increases": "activate",
    "increase": "activate", "stimulates": "activate", "drives": "activate",
    "inhibit": "inhibit", "inhibits": "inhibit", "inhibited": "inhibit",
    "suppress": "inhibit", "suppresses": "inhibit", "repress": "inhibit",
    "represses": "inhibit", "downregulate": "inhibit", "downregulates": "inhibit",
    "down-regulated": "inhibit", "decreases": "inhibit", "decrease": "inhibit",
    "blocks": "inhibit", "block": "inhibit", "prevents": "inhibit",
    "reduces": "inhibit", "reduce": "inhibit",
    "binds": "assoc", "bind": "assoc", "interacts": "assoc", "associates": "assoc",
    "complexes": "assoc", "co-localizes": "assoc", "colocalizes": "assoc",
    "catalyzes": "catalyze", "catalyses": "catalyze", "catalyze": "catalyze",
    "phosphorylates": "catalyze", "cleaves": "catalyze",
    "then": "flow", "leads": "flow", "produces": "flow", "yields": "flow",
    "converts": "flow", "flows": "flow", "next": "flow", "proceeds": "flow",
    "contains": "contain", "includes": "contain", "part-of": "contain",
    "belongs": "contain", "within": "contain", "comprises": "contain",
    "before": "temporal", "after": "temporal", "follows": "temporal",
    "precedes": "temporal",
    # Chinese
    "激活": "activate", "促进": "activate", "上调": "activate", "增强": "activate",
    "诱导": "activate", "提高": "activate", "增加": "activate", "驱动": "activate",
    "抑制": "inhibit", "下调": "inhibit", "阻断": "inhibit", "降低": "inhibit",
    "减少": "inhibit", "阻遏": "inhibit", "抑制性": "inhibit",
    "结合": "assoc", "相互作用": "assoc", "互作": "assoc", "复合": "assoc",
    "催化": "catalyze", "磷酸化": "catalyze", "切割": "catalyze",
    "导致": "flow", "产生": "flow", "转化为": "flow", "生成": "flow",
    "流向": "flow", "随后": "flow", "下一步": "flow",
    "包含": "contain", "属于": "contain", "位于": "contain", "组成": "contain",
    "先于": "temporal", "后于": "temporal", "之后": "temporal", "之前": "temporal",
}

# Fallback palette: Okabe-Ito, colour-blind safe, print stable in greyscale
# because the hues differ in luminance as well as hue.
OKABE_ITO = ["#0072B2", "#D55E00", "#009E73", "#CC79A7", "#E69F00",
             "#56B4E9", "#F0E442", "#000000", "#8C8C8C"]


def canonical_kind(text: str, default: str = "activate") -> str:
    """Map a free-text verb to a canonical relation kind."""
    if not text:
        return default
    raw = str(text).strip().lower()
    if raw in KINDS:
        return raw
    if raw in VERB_MAP:
        return VERB_MAP[raw]
    for verb, kind in sorted(VERB_MAP.items(), key=lambda kv: -len(kv[0])):
        if verb in raw:
            return kind
    return default


def direction_conflict(edge: dict) -> str | None:
    """Detect a verb/semantic mismatch, e.g. verb says 'activates' but kind 'inhibit'."""
    verb = (edge.get("verb") or "").strip().lower()
    kind = edge.get("kind")
    if not verb or kind not in KINDS:
        return None
    mapped = canonical_kind(verb, default=kind)
    if mapped != kind and mapped in ("activate", "inhibit"):
        return (f"edge {edge['src']}->{edge['dst']}: verb '{verb}' maps to "
                f"'{mapped}' but kind is '{kind}'")
    return None


# ---------------------------------------------------------------------------
# Spec normalisation
# ---------------------------------------------------------------------------
def normalize(spec: dict, style: dict) -> tuple[list[dict], list[dict], list[dict], list[str]]:
    """Return (nodes, edges, groups, issues) with defaults applied."""
    issues: list[str] = []
    nodes: list[dict] = []
    seen: set[str] = set()
    for raw in spec.get("nodes", []) or []:
        nid = str(raw.get("id") or "").strip()
        if not nid:
            issues.append("node without id skipped")
            continue
        if nid in seen:
            issues.append(f"duplicate node id '{nid}' renamed to '{nid}#2'")
            nid = f"{nid}#2"
        seen.add(nid)
        node = dict(raw)
        node["id"] = nid
        node["label"] = str(raw.get("label") or nid)
        node["kind"] = (raw.get("kind") or "process").lower()
        node.setdefault("sublabel", raw.get("sub") or "")
        nodes.append(node)

    by_id = {n["id"]: n for n in nodes}
    edges: list[dict] = []
    for raw in spec.get("edges", []) or spec.get("relations", []) or []:
        src = str(raw.get("src") or raw.get("from") or raw.get("source") or "").strip()
        dst = str(raw.get("dst") or raw.get("to") or raw.get("target") or "").strip()
        if src not in by_id or dst not in by_id:
            issues.append(f"edge {src!r}->{dst!r} references an unknown node; dropped")
            continue
        if src == dst:
            issues.append(f"self-loop on '{src}' dropped")
            continue
        kind = canonical_kind(raw.get("kind") or raw.get("type") or raw.get("verb") or "",
                              default="activate")
        edge = dict(raw)
        edge.update({"src": src, "dst": dst, "kind": kind})
        conflict = direction_conflict(edge)
        if conflict:
            issues.append(conflict)
        edges.append(edge)

    groups = []
    for idx, raw in enumerate(spec.get("groups", []) or []):
        members = [m for m in raw.get("members", []) if m in by_id]
        if len(members) < 1:
            issues.append(f"group '{raw.get('id') or idx}' has no valid member; dropped")
            continue
        groups.append({"id": str(raw.get("id") or f"group{idx}"),
                       "label": str(raw.get("label") or ""),
                       "members": members,
                       "parent": raw.get("parent")})
    return nodes, edges, groups, issues


# ---------------------------------------------------------------------------
# Layout
# ---------------------------------------------------------------------------
def node_box(node: dict, style: dict) -> tuple[float, float]:
    size = float(style.get("label_size", 6.8))
    sub_size = float(style.get("sub_size", 5.6))
    max_text = float(style.get("max_label_width", 96))
    lines = wrap(node["label"], size, max_text)
    sub_lines = wrap(node["sublabel"], sub_size, max_text) if node.get("sublabel") else []
    tw = max([measure(l, size)[0] for l in lines] +
             [measure(l, sub_size)[0] for l in sub_lines] + [0])
    pad_x = float(style.get("pad_x", 7.0))
    pad_y = float(style.get("pad_y", 5.0))
    line_h = size * 1.30
    sub_h = sub_size * 1.30
    text_h = len(lines) * line_h + (len(sub_lines) * sub_h + 1.5 if sub_lines else 0)
    w = max(tw + 2 * pad_x, float(style.get("min_node_w", 46)))
    h = max(text_h + 2 * pad_y - (line_h - size * 0.72), float(style.get("min_node_h", 24)))
    if node["kind"] == "decision":
        w = max(w, 74)
        h = max(h, 46)
    return (round(w, 2), round(h, 2))


def _ranks(nodes: list[dict], edges: list[dict], pull_sources: bool = True) -> tuple[dict, list[dict]]:
    """Longest-path layering over directed edges. Returns (rank map, back edges)."""
    ids = [n["id"] for n in nodes]
    directed = [e for e in edges if KINDS.get(e["kind"], {}).get("directed")]
    adj: dict[str, list[str]] = {i: [] for i in ids}
    for e in directed:
        adj[e["src"]].append(e["dst"])

    state: dict[str, int] = {}
    back: set[int] = set()
    order: list[str] = []

    def visit(start: str) -> None:
        stack = [(start, iter(adj[start]))]
        state[start] = 1
        while stack:
            node, it = stack[-1]
            advanced = False
            for nxt in it:
                if state.get(nxt) == 1:
                    for i, e in enumerate(directed):
                        if e["src"] == node and e["dst"] == nxt:
                            back.add(i)
                elif state.get(nxt) is None:
                    state[nxt] = 1
                    stack.append((nxt, iter(adj[nxt])))
                    advanced = True
                    break
            if not advanced:
                state[node] = 2
                order.append(node)
                stack.pop()

    for i in ids:
        if state.get(i) is None:
            visit(i)

    dag = [e for i, e in enumerate(directed) if i not in back]
    indeg = {i: 0 for i in ids}
    for e in dag:
        indeg[e["dst"]] += 1
    rank = {i: 0 for i in ids}
    queue = [i for i in ids if indeg[i] == 0]
    processed = 0
    while queue:
        current = queue.pop(0)
        processed += 1
        for e in dag:
            if e["src"] != current:
                continue
            rank[e["dst"]] = max(rank[e["dst"]], rank[current] + 1)
            indeg[e["dst"]] -= 1
            if indeg[e["dst"]] == 0:
                queue.append(e["dst"])
    if processed < len(ids):
        # residual cycle guard: keep assigned ranks, no crash
        pass

    # A pure source with a single target is placed next to that target instead
    # of at the top of the figure: an inhibitor then sits beside what it
    # inhibits, which removes the long bypass line and the ambiguity it causes.
    if pull_sources and dag:
        outgoing: dict[str, list[str]] = {}
        incoming = {i: 0 for i in ids}
        for e in dag:
            outgoing.setdefault(e["src"], []).append(e["dst"])
            incoming[e["dst"]] += 1
        for nid, targets in outgoing.items():
            if incoming.get(nid, 0) == 0 and len(targets) == 1:
                rank[nid] = max(0, rank[targets[0]] - 1)

    back_edges = [directed[i] for i in sorted(back)]
    return rank, back_edges


def layout(nodes: list[dict], edges: list[dict], groups: list[dict],
           style: dict, regions: list[dict] | None = None) -> dict:
    """Dispatch to fixed-coordinate, banded, or flat layout.

    When every node carries explicit ``x/y/w/h`` (e.g. imported from an existing
    SVG), the layout preserves those coordinates instead of recomputing them.
    This is what makes source-preserving edit possible: relabel or recolour a
    node and the rest of the figure keeps its geometry.
    """
    by_id = {n["id"]: n for n in nodes}
    assigned = {m for r in (regions or []) for m in r.get("members", []) if m in by_id}
    if nodes and all(_has_box(n) for n in nodes):
        return _layout_fixed(nodes, edges, groups, style, regions)
    if regions and assigned:
        return _layout_banded(nodes, edges, groups, style, regions)
    return _layout_flat(nodes, edges, groups, style)


def _has_box(node: dict) -> bool:
    for key in ("x", "y", "w", "h"):
        value = node.get(key)
        if value is None or isinstance(value, (str,)) and not str(value).strip():
            return False
        try:
            float(value)
        except (TypeError, ValueError):
            return False
    return True


def _layout_fixed(nodes: list[dict], edges: list[dict], groups: list[dict],
                  style: dict, regions: list[dict] | None = None) -> dict:
    """Use node-declared coordinates; route edges with the standard router.

    Coordinates are treated as PostScript points (the SVG viewBox unit). The
    canvas is sized to the content bounding box plus the declared margin.
    """
    pos = {}
    for node in nodes:
        pos[node["id"]] = (float(node["x"]), float(node["y"]),
                           float(node["w"]), float(node["h"]))

    margin = float(style.get("margin", 12))
    if pos:
        x0 = min(b[0] for b in pos.values())
        y0 = min(b[1] for b in pos.values())
        x1 = max(b[0] + b[2] for b in pos.values())
        y1 = max(b[1] + b[3] for b in pos.values())
    else:
        x0 = y0 = x1 = y1 = 0.0
    page_w = max(x1 - x0 + 2 * margin, mm(float(style.get("min_width_mm", 60))))

    # Shift content so its top-left lands on the margin.
    dx, dy = margin - x0, margin - y0
    for nid in list(pos):
        x, y, w, h = pos[nid]
        pos[nid] = (round(x + dx, 2), round(y + dy, 2), w, h)

    rank = {n["id"]: 0 for n in nodes}
    back_edges = []
    routes = _route_edges(edges, pos, rank, back_edges,
                          float(style.get("gap_y", 30)), page_w, style)
    _route_long_edges(routes, pos, page_w, style)

    layers = [[n["id"] for n in nodes]]
    stats = {
        "n_nodes": len(nodes), "n_edges": len(edges), "n_ranks": 1,
        "back_edges": 0, "node_overlaps": _count_node_overlaps(pos),
        "edge_node_hits": _count_edge_hits(routes, pos),
        "crossings": _count_crossings(routes), "layers": layers,
        "mode": "fixed",
    }
    return {"pos": pos, "routes": routes, "ranks": rank, "stats": stats,
            "layers": layers, "width": page_w,
            "region_boxes": None}


def _layout_banded(nodes: list[dict], edges: list[dict], groups: list[dict],
                   style: dict, regions: list[dict]) -> dict:
    """Compartments become horizontal bands, top to bottom in declared order.

    A mechanism figure reads top-down across compartments (membrane, cytoplasm,
    nucleus), so members of one compartment must not be interleaved with another.
    Each band is laid out on its own and then stacked; relations that cross a band
    boundary are routed through the gap between bands.
    """
    by_id = {n["id"]: n for n in nodes}
    region_of: dict[str, int] = {}
    bands = []
    for idx, region in enumerate(regions):
        members = [m for m in region.get("members", []) if m in by_id]
        if not members:
            continue
        for m in members:
            region_of[m] = idx
        bands.append((region, members))
    leftover = [n for n in nodes if n["id"] not in region_of]
    if leftover:
        if not any(b[0].get("id") == "unassigned" for b in bands):
            bands.append(({"id": "unassigned", "label": ""},
                          [n["id"] for n in leftover]))
        for node in leftover:
            region_of[node["id"]] = len(regions)

    margin = float(style.get("margin", 12))
    pad = float(style.get("band_pad", 7))
    label_h = float(style.get("sub_size", 5.6)) + 6.0
    band_gap = float(style.get("band_gap", 10))

    local_style = dict(style)
    local_style["margin"] = 0.0
    local_style["width_mm"] = 400.0        # let the natural width win inside a band

    parts = []
    for region, members in bands:
        ids = set(members)
        sub_nodes = [by_id[m] for m in members]
        sub_edges = [e for e in edges if e["src"] in ids and e["dst"] in ids]
        local = _layout_flat(sub_nodes, sub_edges, [], local_style)
        height = max((p[1] + p[3]) for p in local["pos"].values())
        parts.append({"region": region, "members": members, "local": local,
                      "width": local["width"], "height": height})

    widest = max(p["width"] + 2 * pad for p in parts)
    page_w = min(mm(float(style.get("width_mm", 180))),
                 max(widest, mm(float(style.get("min_width_mm", 60)))))

    pos: dict[str, tuple[float, float, float, float]] = {}
    routes: list[dict] = []
    region_boxes = []
    cursor = float(style.get("margin", 12))
    for part in parts:
        local = part["local"]
        x_off = (page_w - part["width"]) / 2.0
        y_off = cursor + (label_h if part["region"].get("label") else pad)
        for nid, (x, y, w, h) in local["pos"].items():
            pos[nid] = (round(x + x_off, 2), round(y + y_off, 2), w, h)
        for route in local["routes"]:
            routes.append({**route,
                           "pts": [(round(p[0] + x_off, 2), round(p[1] + y_off, 2))
                                   for p in route["pts"]]})
        box = (x_off - pad, cursor, part["width"] + 2 * pad,
               part["height"] + pad + (label_h if part["region"].get("label") else 0))
        if part["region"].get("id") != "unassigned":
            region_boxes.append((part["region"], box))
        cursor = box[1] + box[3] + band_gap

    # Cross-band relations.
    for idx, edge in enumerate(edges):
        ra, rb = region_of.get(edge["src"]), region_of.get(edge["dst"])
        if ra is None or rb is None or ra == rb:
            continue
        a, b = pos[edge["src"]], pos[edge["dst"]]
        down = rb > ra
        if down:
            sx, sy = a[0] + a[2] / 2, a[1] + a[3]
            tx, ty = b[0] + b[2] / 2, b[1]
            if abs(sx - tx) < 1.0:
                pts = [(sx, sy), (tx, ty)]
            else:
                mid = sy + (ty - sy) * 0.5
                pts = [(sx, sy), (sx, mid), (tx, mid), (tx, ty)]
        else:
            channel = page_w - 3.0 + (idx % 3) * 3.0
            sx, sy = a[0] + a[2] / 2, a[1] + a[3]
            tx, ty = b[0] + b[2] / 2, b[1] + b[3]
            pts = [(sx, sy), (channel, sy + 4), (channel, ty - 4), (tx, ty)]
        routes.append({"src": edge["src"], "dst": edge["dst"], "kind": edge["kind"],
                       "pts": [(round(p[0], 2), round(p[1], 2)) for p in pts],
                       "label": edge.get("label") or "", "back": not down,
                       "verb": edge.get("verb") or ""})

    _route_long_edges(routes, pos, page_w, style)

    stats = {
        "n_nodes": len(nodes),
        "n_edges": len(edges),
        "n_ranks": len(parts),
        "back_edges": sum(1 for r in routes if r.get("back")),
        "node_overlaps": _count_node_overlaps(pos),
        "edge_node_hits": _count_edge_hits(routes, pos),
        "crossings": _count_crossings(routes),
        "layers": [[n for n in part["members"]] for part in parts],
        "mode": "banded",
    }
    return {"pos": pos, "routes": routes, "ranks": {n: region_of.get(n, 0) for n in pos},
            "stats": stats, "layers": stats["layers"], "width": page_w,
            "region_boxes": region_boxes}


def _route_hits(route: dict, pos: dict) -> int:
    pts = route["pts"]
    hits = 0
    for nid, box in pos.items():
        if nid in (route["src"], route["dst"]):
            continue
        for k in range(len(pts) - 1):
            if _seg_hits_box(pts[k], pts[k + 1], box):
                hits += 1
                break
    return hits


def _row_of(box, pos):
    """All boxes whose vertical extent overlaps this one (same rank row)."""
    return [b for b in pos.values()
            if b[1] < box[1] + box[3] - 0.5 and b[1] + b[3] > box[1] + 0.5]


def _route_long_edges(routes: list[dict], pos: dict, page_w: float, style: dict) -> None:
    """Send relations that skip ranks around the outside instead of through nodes.

    A vertical drop at the target x runs straight through every box in the ranks
    in between, which is the failure mode reviewers describe as an unreadable
    figure. Such relations leave the source downwards into the free gap band
    below its row, travel in a narrow channel beside the columns, and enter the
    target from above. Only relations that actually intersect a box are rerouted,
    so ordinary adjacent-rank links keep their straight form.
    """
    if not pos:
        return
    min_x = min(b[0] for b in pos.values())
    max_x = max(b[0] + b[2] for b in pos.values())
    left_lane = 0
    right_lane = 0
    for route in routes:
        a, b = pos[route["src"]], pos[route["dst"]]
        if _route_hits(route, pos) == 0:
            continue
        src_row = _row_of(a, pos)
        dst_row = _row_of(b, pos)
        y1 = max(box[1] + box[3] for box in src_row) + min(6.0, float(style.get("gap_y", 30)) / 3)
        y2 = min(box[1] for box in dst_row) - min(6.0, float(style.get("gap_y", 30)) / 3)
        if y2 <= y1 + 4:
            continue
        acx, bcx = a[0] + a[2] / 2, b[0] + b[2] / 2
        cost_left = (acx - min_x) + (bcx - min_x)
        cost_right = (max_x - acx) + (max_x - bcx)
        if cost_right <= cost_left:
            cx = max_x + 6 + right_lane * 5.0
            right_lane += 1
        else:
            cx = min_x - 6 - left_lane * 5.0
            left_lane += 1
        cx = min(max(cx, 2.0), page_w - 2.0)
        sx = route["pts"][0][0]          # keep the slot anchor on the source edge
        sy = a[1] + a[3]
        tx = route["pts"][-1][0]         # and the slot anchor on the target edge
        route["pts"] = [(round(sx, 2), round(sy, 2)), (round(sx, 2), round(y1, 2)),
                        (round(cx, 2), round(y1, 2)), (round(cx, 2), round(y2, 2)),
                        (round(tx, 2), round(y2, 2)), (round(tx, 2), round(b[1], 2))]
        route["side_route"] = True


def _layout_flat(nodes: list[dict], edges: list[dict], groups: list[dict],
                 style: dict) -> dict:
    """Compute node boxes and routed edges.

    Returns {"pos": {id: (x, y, w, h)}, "routes": [...], "ranks": {...},
             "stats": {...}} with x/y as the top-left corner in points.
    """
    margin = float(style.get("margin", 12))
    gap_x = float(style.get("gap_x", 16))
    gap_y = float(style.get("gap_y", 30))
    page_w = mm(float(style.get("width_mm", 180)))

    sizes = {n["id"]: node_box(n, style) for n in nodes}
    rank, back_edges = _ranks(nodes, edges, bool(style.get("pull_sources", True)))
    n_ranks = max(rank.values()) + 1 if rank else 1

    layers: list[list[str]] = [[] for _ in range(n_ranks)]
    for n in nodes:
        layers[rank[n["id"]]].append(n["id"])

    # Ordering: start with declared order, then barycentre sweeps.
    parent_adj: dict[str, list[str]] = {n["id"]: [] for n in nodes}
    child_adj: dict[str, list[str]] = {n["id"]: [] for n in nodes}
    for e in edges:
        if KINDS.get(e["kind"], {}).get("directed"):
            parent_adj[e["dst"]].append(e["src"])
            child_adj[e["src"]].append(e["dst"])

    def barycentre(layer: list[str], neighbours: dict[str, list[str]],
                   reference: dict[str, float]) -> list[str]:
        scored = []
        for idx, nid in enumerate(layer):
            refs = [reference[p] for p in neighbours[nid] if p in reference]
            score = sum(refs) / len(refs) if refs else reference.get(nid, idx)
            scored.append((score, idx, nid))
        scored.sort()
        return [s[2] for s in scored]

    for _ in range(4):
        for r in range(1, n_ranks):
            prev = {nid: float(idx) for idx, nid in enumerate(layers[r - 1])}
            layers[r] = barycentre(layers[r], parent_adj, prev)
        for r in range(n_ranks - 2, -1, -1):
            nxt = {nid: float(idx) for idx, nid in enumerate(layers[r + 1])}
            layers[r] = barycentre(layers[r], child_adj, nxt)

    # Coordinate assignment.
    pos: dict[str, tuple[float, float, float, float]] = {}
    rank_height = []
    for r in range(n_ranks):
        rank_height.append(max([sizes[nid][1] for nid in layers[r]] or [40.0]))

    # Natural width: widest rank at the declared inter-node gap. The canvas is
    # never wider than the journal column width, and never padded beyond content.
    natural = 0.0
    for r in range(n_ranks):
        widths = [sizes[nid][0] for nid in layers[r]]
        natural = max(natural, sum(widths) + gap_x * max(0, len(widths) - 1))
    page_w = min(page_w, max(natural + 2 * margin, mm(float(style.get("min_width_mm", 60)))))

    y = margin
    for r in range(n_ranks):
        widths = [sizes[nid][0] for nid in layers[r]]
        total = sum(widths)
        available = page_w - 2 * margin - total
        if len(widths) > 1:
            gap_x_eff = max(6.0, min(gap_x, available / (len(widths) - 1)))
        else:
            gap_x_eff = gap_x
        total = total + gap_x_eff * max(0, len(widths) - 1)
        x = (page_w - total) / 2.0
        for idx, nid in enumerate(layers[r]):
            w, h = sizes[nid]
            pos[nid] = (round(x, 2), round(y, 2), w, h)
            x += w + gap_x_eff
        y += rank_height[r] + gap_y

    # Median alignment pass: nudge single-child nodes towards their parent.
    for r in range(1, n_ranks):
        for nid in layers[r]:
            refs = [pos[p][0] + pos[p][2] / 2 for p in parent_adj[nid]]
            if len(refs) != 1:
                continue
            target = refs[0] - pos[nid][2] / 2
            peers = [q for q in layers[r] if q != nid]
            if not peers:
                pos[nid] = (round(target, 2), pos[nid][1], pos[nid][2], pos[nid][3])
            else:
                lo = min((pos[q][0] + pos[q][2] for q in peers if pos[q][0] < pos[nid][0]),
                         default=float("inf"))
                hi = max((pos[q][0] for q in peers if pos[q][0] > pos[nid][0]),
                         default=-float("inf"))
                lo_ok = lo + gap_x if lo != float("inf") else margin
                hi_ok = hi - gap_x - pos[nid][2] if hi != -float("inf") else page_w - margin - pos[nid][2]
                pos[nid] = (round(max(lo_ok, min(hi_ok, target)), 2),
                            pos[nid][1], pos[nid][2], pos[nid][3])

    # Rebuild layers order after nudges (keeps routing consistent with geometry).
    for r in range(n_ranks):
        layers[r] = sorted(layers[r], key=lambda n: pos[n][0])

    routes = _route_edges(edges, pos, rank, back_edges, gap_y, page_w, style)
    _route_long_edges(routes, pos, page_w, style)
    stats = {
        "n_nodes": len(nodes),
        "n_edges": len(edges),
        "n_ranks": n_ranks,
        "back_edges": len(back_edges),
        "node_overlaps": _count_node_overlaps(pos),
        "edge_node_hits": _count_edge_hits(routes, pos),
        "crossings": _count_crossings(routes),
        "layers": [list(l) for l in layers],
    }
    return {"pos": pos, "routes": routes, "ranks": rank, "stats": stats,
            "layers": layers, "width": page_w}


def _overlap(a, b, pad=0.0) -> bool:
    return not (a[0] + a[2] + pad <= b[0] or b[0] + b[2] + pad <= a[0] or
                a[1] + a[3] + pad <= b[1] or b[1] + b[3] + pad <= a[1])


def _count_node_overlaps(pos: dict) -> int:
    ids = list(pos)
    count = 0
    for i in range(len(ids)):
        for j in range(i + 1, len(ids)):
            if _overlap(pos[ids[i]], pos[ids[j]]):
                count += 1
    return count


def _seg_hits_box(p1, p2, box, pad=1.5) -> bool:
    x0, y0, x1, y1 = box[0] - pad, box[1] - pad, box[0] + box[2] + pad, box[1] + box[3] + pad
    if abs(p1[0] - p2[0]) < 1e-6:  # vertical
        if not (x0 <= p1[0] <= x1):
            return False
        lo, hi = sorted((p1[1], p2[1]))
        return not (hi < y0 or lo > y1)
    if abs(p1[1] - p2[1]) < 1e-6:  # horizontal
        if not (y0 <= p1[1] <= y1):
            return False
        lo, hi = sorted((p1[0], p2[0]))
        return not (hi < x0 or lo > x1)
    # diagonal: Liang-Barsky clipping
    dx, dy = p2[0] - p1[0], p2[1] - p1[1]
    t0, t1 = 0.0, 1.0
    for edge, cond in ((-dx, p1[0] - x0), (dx, x1 - p1[0]),
                       (-dy, p1[1] - y0), (dy, y1 - p1[1])):
        if abs(edge) < 1e-9:
            if cond < 0:
                return False
            continue
        t = cond / edge
        if edge < 0:
            t0 = max(t0, t)
        else:
            t1 = min(t1, t)
    return t0 < t1


def _count_edge_hits(routes: list[dict], pos: dict) -> int:
    hits = 0
    for route in routes:
        pts = route["pts"]
        for nid, box in pos.items():
            if nid in (route["src"], route["dst"]):
                continue
            for k in range(len(pts) - 1):
                if _seg_hits_box(pts[k], pts[k + 1], box):
                    hits += 1
                    break
    return hits


def _seg_intersect(a1, a2, b1, b2) -> bool:
    def orient(p, q, r):
        val = (q[1] - p[1]) * (r[0] - q[0]) - (q[0] - p[0]) * (r[1] - q[1])
        if abs(val) < 1e-9:
            return 0
        return 1 if val > 0 else 2

    o1, o2 = orient(a1, a2, b1), orient(a1, a2, b2)
    o3, o4 = orient(b1, b2, a1), orient(b1, b2, a2)
    return o1 != o2 and o3 != o4


def _count_crossings(routes: list[dict]) -> int:
    count = 0
    segs = []
    for r in routes:
        for k in range(len(r["pts"]) - 1):
            segs.append((r["src"], r["dst"], r["pts"][k], r["pts"][k + 1]))
    for i in range(len(segs)):
        for j in range(i + 1, len(segs)):
            if {segs[i][0], segs[i][1]} & {segs[j][0], segs[j][1]}:
                continue
            if (_seg_intersect(segs[i][2], segs[i][3], segs[j][2], segs[j][3]) or
                    _seg_intersect(segs[i][2], segs[i][3], segs[j][3], segs[j][2]) or
                    _seg_intersect(segs[i][3], segs[i][2], segs[j][2], segs[j][3])):
                count += 1
    return count


def _route_edges(edges, pos, rank, back_edges, gap_y, page_w, style) -> list[dict]:
    back_ids = {(e["src"], e["dst"]) for e in back_edges}

    # Several relations may enter or leave one node. Anchor each of them at its
    # own point on the shared edge so markers never stack on top of one another.
    into: dict[str, list[str]] = {}
    outof: dict[str, list[str]] = {}
    for idx, e in enumerate(edges):
        if rank[e["dst"]] > rank[e["src"]]:
            into.setdefault(e["dst"], []).append(idx)
            outof.setdefault(e["src"], []).append(idx)
    slot_in: dict[int, tuple[int, int]] = {}
    slot_out: dict[int, tuple[int, int]] = {}
    for nid, idxs in into.items():
        idxs.sort(key=lambda i: pos[edges[i]["src"]][0])
        for k, i in enumerate(idxs):
            slot_in[i] = (k + 1, len(idxs) + 1)
    for nid, idxs in outof.items():
        idxs.sort(key=lambda i: pos[edges[i]["dst"]][0])
        for k, i in enumerate(idxs):
            slot_out[i] = (k + 1, len(idxs) + 1)

    lane_counter: dict[tuple, int] = {}
    min_x = min(b[0] for b in pos.values()) if pos else 0.0
    max_x = max(b[0] + b[2] for b in pos.values()) if pos else 0.0
    routes = []
    for idx, e in enumerate(edges):
        src, dst = e["src"], e["dst"]
        a, b = pos[src], pos[dst]
        ra, rb = rank[src], rank[dst]
        is_back = (src, dst) in back_ids or rb < ra
        lane_key = (ra, rb)
        lane = lane_counter.get(lane_key, 0)
        lane_counter[lane_key] = lane + 1

        if rb > ra:
            ki, ni = slot_in.get(idx, (1, 2))
            ko, no = slot_out.get(idx, (1, 2))
            sx = a[0] + a[2] * ko / no
            sy = a[1] + a[3]
            tx = b[0] + b[2] * ki / ni
            ty = b[1]
            if abs(sx - tx) < 1.0:
                pts = [(sx, sy), (tx, ty)]
            else:
                frac = 0.5 + (lane % 4 - 1.5) * 0.1
                frac = min(0.72, max(0.28, frac))
                mid = sy + (ty - sy) * frac
                pts = [(sx, sy), (sx, mid), (tx, mid), (tx, ty)]
        elif is_back:
            # Feedback relation: leave sideways, travel in a channel beside the
            # column, and enter the target from the same side. The channel is
            # kept just outside the boxes so the vertical run stays clear.
            acy = a[1] + a[3] / 2
            bcy = b[1] + b[3] / 2
            if (b[0] + b[2] / 2) <= (a[0] + a[2] / 2):
                sx, sy = a[0] + a[2], acy
                tx, ty = b[0] + b[2], bcy
                cx = min(max_x + 5 + lane * 4.0, page_w - 3.0)
            else:
                sx, sy = a[0], acy
                tx, ty = b[0], bcy
                cx = max(min_x - 5 - lane * 4.0, 3.0)
            pts = [(sx, sy), (cx, sy), (cx, ty), (tx, ty)]
        else:  # same rank, side by side
            acy, bcy = a[1] + a[3] / 2, b[1] + b[3] / 2
            same_row = abs(acy - bcy) < min(a[3], b[3]) * 0.6
            if same_row and b[0] >= a[0] + a[2]:
                pts = [(a[0] + a[2], acy), (b[0], bcy)]
            elif same_row and a[0] >= b[0] + b[2]:
                pts = [(a[0], acy), (b[0] + b[2], bcy)]
            else:
                mid_y = min(a[1], b[1]) - 10 - lane * 5.0
                sx = a[0] + a[2] / 2 if b[0] >= a[0] else a[0]
                tx = b[0] + b[2] / 2 if b[0] >= a[0] else b[0] + b[2]
                pts = [(sx, acy), (sx, mid_y), (tx, mid_y), (tx, bcy)]
        routes.append({"src": src, "dst": dst, "kind": e["kind"],
                       "pts": [(round(p[0], 2), round(p[1], 2)) for p in pts],
                       "label": e.get("label") or "", "back": is_back,
                       "verb": e.get("verb") or ""})
    return routes


# ---------------------------------------------------------------------------
# Rendering
# ---------------------------------------------------------------------------
def arrow(scene: Scene, tip, direction, head="triangle", colour="#000000",
          length=7.0, width=5.0, layer="arrows", eid=None) -> None:
    """Draw a marker at ``tip`` pointing along ``direction``."""
    dx, dy = direction
    norm = math.hypot(dx, dy) or 1.0
    ux, uy = dx / norm, dy / norm
    px, py = -uy, ux
    tipx, tipy = tip
    base_x, base_y = tipx - ux * length, tipy - uy * length
    if head == "triangle":
        scene.polygon([(tipx, tipy),
                       (base_x + px * width / 2, base_y + py * width / 2),
                       (base_x - px * width / 2, base_y - py * width / 2)],
                      fill=colour, stroke=colour, sw=0.4, layer=layer, eid=eid)
    elif head == "bar":
        half = width * 0.85
        x1, y1 = tipx + px * half, tipy + py * half
        x2, y2 = tipx - px * half, tipy - py * half
        scene.polyline([(x1, y1), (x2, y2)], stroke=colour, sw=1.8, layer=layer, eid=eid)
    elif head == "circle":
        scene.ellipse(tipx - ux * 4.0, tipy - uy * 4.0, 2.6, 2.6, fill="#ffffff",
                      stroke=colour, sw=0.8, layer=layer, eid=eid)


def render_graph(spec: dict, style: dict, palette: list[str] | None = None) -> tuple[Scene, dict]:
    """Build the scene for a node-link figure. Returns (scene, layout_result)."""
    palette = palette or list(style.get("palette") or OKABE_ITO)
    nodes, edges, groups, issues = normalize(spec, style)
    regions = spec.get("regions") or []
    result = layout(nodes, edges, groups, style, regions)
    result["issues"] = issues
    pos, routes = result["pos"], result["routes"]
    page_w = result.get("width") or mm(float(style.get("width_mm", 180)))

    scene = Scene(width_mm=page_w / PT_PER_MM,
                  title=spec.get("title") or "scientific schematic",
                  meta={"kind": "node-link", "spec_title": spec.get("title"),
                        "n_nodes": len(nodes), "n_edges": len(edges),
                        "source": spec.get("source_ref", "")})
    scene.layer("figure", "figure background")
    scene.layer("regions", "region boxes")
    scene.layer("nodes", "nodes")
    scene.layer("edges", "relations")
    scene.layer("arrows", "relation markers")
    scene.layer("labels", "text")
    scene.layer("legend", "legend")

    # Region / compartment boxes behind everything.
    boxes_by_region = result.get("region_boxes")
    if boxes_by_region:
        for region, (x0, y0, bw, bh) in boxes_by_region:
            scene.rect(x0, y0, bw, bh, fill=region.get("fill", "#F7F8FA"),
                       stroke=region.get("stroke", "#C9CED6"), sw=0.6, rx=4,
                       layer="regions", eid=f"region-{region.get('id')}",
                       meta={"role": "region", "label": region.get("label", ""),
                             "members": region.get("members", []),
                             "src": region.get("source", "")})
            if region.get("label"):
                scene.text(x0 + 5, y0 + 3.5, region["label"],
                           size=float(style.get("sub_size", 5.6)) + 0.2,
                           anchor="start", va="top", weight="bold",
                           fill=region.get("label_color", "#4A5568"), layer="labels",
                           eid=f"region-label-{region.get('id')}")
    else:
        for region in regions:
            members = [m for m in region.get("members", []) if m in pos]
            if not members:
                continue
            x0 = min(pos[m][0] for m in members) - 8
            y0 = min(pos[m][1] for m in members) - 14
            x1 = max(pos[m][0] + pos[m][2] for m in members) + 8
            y1 = max(pos[m][1] + pos[m][3] for m in members) + 6
            scene.rect(x0, y0, x1 - x0, y1 - y0, fill=region.get("fill", "#F7F8FA"),
                       stroke=region.get("stroke", "#C9CED6"), sw=0.6, rx=4,
                       layer="regions", eid=f"region-{region.get('id')}",
                       meta={"role": "region", "label": region.get("label", ""),
                             "members": members, "src": region.get("source", "")})
            if region.get("label"):
                scene.text(x0 + 5, y0 + 4, region["label"],
                           size=float(style.get("sub_size", 5.6)) + 0.2,
                           anchor="start", va="top", weight="bold",
                           fill=region.get("label_color", "#4A5568"), layer="labels",
                           eid=f"region-label-{region.get('id')}")

    # Containment groups drawn as dashed enclosures.
    for g in groups:
        members = [m for m in g["members"] if m in pos]
        if not members:
            continue
        x0 = min(pos[m][0] for m in members) - 6
        y0 = min(pos[m][1] for m in members) - 12
        x1 = max(pos[m][0] + pos[m][2] for m in members) + 6
        y1 = max(pos[m][1] + pos[m][3] for m in members) + 6
        scene.rect(x0, y0, x1 - x0, y1 - y0, fill="none", stroke="#7A8699", sw=0.6,
                   rx=3, dash="4 3", layer="regions", eid=f"group-{g['id']}",
                   meta={"role": "group", "label": g["label"], "members": members})
        if g["label"]:
            scene.text(x0 + 4, y0 + 2.5, g["label"], size=float(style.get("sub_size", 5.6)),
                       anchor="start", va="top", fill="#4A5568", layer="labels",
                       eid=f"group-label-{g['id']}")

    # Edges, then nodes so arrows terminate cleanly on node borders.
    node_meta = {n["id"]: n for n in nodes}
    for route in routes:
        spec_kind = KINDS[route["kind"]]
        colour = spec_kind.get("color") or "#333333"
        line_sw = float(style.get("edge_sw", 0.9))
        dashes = spec_kind.get("dash")
        pts = route["pts"]
        scene.polyline(pts[:-1] if spec_kind["head"] != "none" else pts,
                       stroke=colour, sw=line_sw, dash=dashes, layer="edges",
                       eid=f"edge-{route['src']}-{route['dst']}",
                       meta={"role": "relation", "from": route["src"],
                             "to": route["dst"], "kind": route["kind"],
                             "verb": route["verb"]})
        if spec_kind["head"] != "none":
            # shorten the final segment so the line stops at the marker base
            tip = pts[-1]
            prev = pts[-2]
            dx, dy = tip[0] - prev[0], tip[1] - prev[1]
            norm = math.hypot(dx, dy) or 1.0
            trim = 6.4
            tip_line = (tip[0] - dx / norm * trim, tip[1] - dy / norm * trim)
            scene.polyline([pts[-2], tip_line], stroke=colour, sw=line_sw, dash=dashes,
                           layer="edges", eid=f"edge-{route['src']}-{route['dst']}-head")
            arrow(scene, tip, (dx, dy), head=spec_kind["head"], colour=colour,
                  layer="arrows", eid=f"arrow-{route['src']}-{route['dst']}")
        if route["label"]:
            mid = _path_midpoint(pts)
            tw, th = measure(route["label"], float(style.get("edge_label_size", 5.4)))
            scene.rect(mid[0] - tw / 2 - 1.2, mid[1] - th / 2 - 0.8, tw + 2.4, th + 1.6,
                       fill="#FFFFFF", stroke="none", sw=0, layer="labels",
                       eid=f"edge-label-bg-{route['src']}-{route['dst']}")
            scene.text(mid[0], mid[1], route["label"],
                       size=float(style.get("edge_label_size", 5.4)), anchor="middle",
                       va="middle", fill="#333333", layer="labels",
                       eid=f"edge-label-{route['src']}-{route['dst']}")

    for nid, box in pos.items():
        node = node_meta[nid]
        _draw_node(scene, node, box, style, palette)

    # Compact key for the relation kinds actually used. Marker shape carries the
    # meaning (arrow / bar / open circle), so colour is not overloaded.
    if spec.get("relation_legend", True) is not False:
        order = ("activate", "inhibit", "catalyze", "flow", "temporal", "assoc",
                 "activate_indirect", "inhibit_indirect")
        present = [k for k in order if any(r["kind"] == k for r in routes)]
        if len(present) >= 2:
            bottom = max(b[1] + b[3] for b in pos.values())
            _relation_legend(scene, present, style,
                             float(style.get("margin", 12)), bottom + 16, page_w)
    return scene, result


def _relation_legend(scene: Scene, kinds: list[str], style: dict, x_start: float,
                     y: float, page_w: float) -> None:
    size = float(style.get("edge_label_size", 5.4))
    cursor, row_y = x_start, y
    scene.rect(x_start - 4, row_y - 8, page_w - 2 * x_start + 8, 0, fill="none",
               stroke="none", sw=0, layer="legend", eid="legend-frame")
    for kind in kinds:
        meta = KINDS[kind]
        label = meta["label"]
        width = 23 + measure(label, size)[0] + 14
        if cursor + width > page_w - x_start:
            cursor, row_y = x_start, row_y + 12
        scene.polyline([(cursor, row_y), (cursor + 18, row_y)], stroke="#333333",
                       sw=float(style.get("edge_sw", 0.9)), dash=meta["dash"],
                       layer="legend", eid=f"legend-line-{kind}")
        if meta["head"] != "none":
            arrow(scene, (cursor + 18, row_y), (1, 0), head=meta["head"],
                  colour="#333333", layer="legend", eid=f"legend-marker-{kind}")
        scene.text(cursor + 23, row_y, label, size=size, anchor="start",
                   va="middle", fill="#333333", layer="legend",
                   eid=f"legend-text-{kind}")
        cursor += width


def _path_midpoint(pts):
    total = 0.0
    segs = []
    for k in range(len(pts) - 1):
        d = math.hypot(pts[k + 1][0] - pts[k][0], pts[k + 1][1] - pts[k][1])
        segs.append(d)
        total += d
    target = total / 2
    for k, d in enumerate(segs):
        if target <= d and d > 0:
            t = target / d
            return (pts[k][0] + (pts[k + 1][0] - pts[k][0]) * t,
                    pts[k][1] + (pts[k + 1][1] - pts[k][1]) * t)
        target -= d
    return pts[-1]


def _draw_node(scene: Scene, node: dict, box, style: dict, palette: list[str]) -> None:
    x, y, w, h = box
    size = float(style.get("label_size", 6.8))
    sub_size = float(style.get("sub_size", 5.6))
    role = node.get("role") or node["kind"]
    kind = node["kind"]
    fill = node.get("fill")
    stroke = node.get("stroke")
    if not fill:
        idx = ["process", "input", "output", "phenotype", "molecule", "decision",
               "pathway", "inhibitor"].index(kind) % len(palette) if kind in (
            "process", "input", "output", "phenotype", "molecule", "decision",
            "pathway", "inhibitor") else 0
        fill = {"process": "#EAF2FA", "input": "#E8F5EC", "output": "#FDEEEA",
                "phenotype": "#F3EAF7", "molecule": "#FFF6DB", "decision": "#FFFFFF",
                "pathway": "#EFF3F7", "inhibitor": "#F2F2F2"}.get(kind, "#EAF2FA")
        _ = idx
    if not stroke:
        stroke = {"process": "#2C6FA8", "input": "#2E8B57", "output": "#B5533C",
                  "phenotype": "#7A4B99", "molecule": "#A8791C", "decision": "#5B6673",
                  "pathway": "#5B6673", "inhibitor": "#7A8699"}.get(kind, "#2C6FA8")

    meta = {"role": "entity", "id": node["id"], "label": node["label"],
            "type": kind, "src": node.get("source", ""),
            "alias": node.get("alias", "")}
    if kind == "molecule":
        scene.ellipse(x + w / 2, y + h / 2, w / 2, h / 2, fill=fill, stroke=stroke,
                      sw=0.9, layer="nodes", eid=f"node-{node['id']}", meta=meta)
    elif kind == "decision":
        scene.polygon([(x + w / 2, y), (x + w, y + h / 2), (x + w / 2, y + h),
                       (x, y + h / 2)], fill=fill, stroke=stroke, sw=0.9,
                      layer="nodes", eid=f"node-{node['id']}", meta=meta)
    elif kind == "phenotype":
        scene.rect(x, y, w, h, fill=fill, stroke=stroke, sw=1.0, rx=h / 2,
                   layer="nodes", eid=f"node-{node['id']}", meta=meta)
    elif kind == "inhibitor":
        scene.rect(x, y, w, h, fill=fill, stroke=stroke, sw=0.9, rx=2,
                   dash="3 2", layer="nodes", eid=f"node-{node['id']}", meta=meta)
    else:
        scene.rect(x, y, w, h, fill=fill, stroke=stroke, sw=0.9, rx=3,
                   layer="nodes", eid=f"node-{node['id']}", meta=meta)

    lines = wrap(node["label"], size, w - 8)
    sub_lines = wrap(node["sublabel"], sub_size, w - 8) if node.get("sublabel") else []
    line_h = size * 1.30
    block_h = len(lines) * line_h + (len(sub_lines) * sub_size * 1.30 if sub_lines else 0)
    ty = y + (h - block_h) / 2 + size * 0.80
    for i, line in enumerate(lines):
        scene.text(x + w / 2, ty + i * line_h, line, size=size, anchor="middle",
                   va="baseline", fill="#1A1A1A", layer="labels",
                   eid=f"label-{node['id']}" + (f"-{i}" if i else ""))
    if sub_lines:
        sy = ty + len(lines) * line_h - size * 0.10 + sub_size * 0.75
        for i, line in enumerate(sub_lines):
            scene.text(x + w / 2, sy + i * sub_size * 1.30, line, size=sub_size,
                       anchor="middle", va="baseline", italic=True,
                       fill="#4A5568", layer="labels",
                       eid=f"sublabel-{node['id']}" + (f"-{i}" if i else ""))
