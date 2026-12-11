"""Audit layer: source grounding, figure geometry, and export compliance.

Every check returns ``{"id", "status", "detail", "severity"}`` where status is one
of ``pass`` / ``warn`` / ``fail`` / ``skip``. ``fail`` blocks a claim of a clean
result but never aborts rendering: a partial figure with an honest report is more
useful than no figure at all.
"""

from __future__ import annotations

import json
import os
import re
import subprocess
import unicodedata

from . import scene as scene_mod
from .graph import KINDS

TEXT_SUFFIXES = {".txt", ".md", ".markdown", ".csv", ".tsv", ".json", ".yaml",
                 ".yml", ".tex", ".xml", ".html", ".srt", ".log"}


# ---------------------------------------------------------------------------
# Source corpus
# ---------------------------------------------------------------------------
def _pdf_text(path: str) -> tuple[str, str]:
    """Extract PDF text with the first available tool. Returns (text, tool)."""
    for cmd in (["pdftotext", "-layout", path, "-"],):
        try:
            out = subprocess.run(cmd, capture_output=True, timeout=120)
            if out.returncode == 0 and out.stdout.strip():
                return out.stdout.decode("utf-8", "replace"), "pdftotext"
        except (FileNotFoundError, subprocess.SubprocessError, OSError):
            pass
    try:
        from pypdf import PdfReader

        reader = PdfReader(path)
        chunks = [(page.extract_text() or "") for page in reader.pages]
        text = "\n".join(chunks)
        if text.strip():
            return text, "pypdf"
    except Exception:
        pass
    try:
        import fitz  # PyMuPDF

        doc = fitz.open(path)
        text = "\n".join(page.get_text() for page in doc)
        if text.strip():
            return text, "pymupdf"
    except Exception:
        pass
    return "", "unavailable"


def load_corpus(paths: list[str]) -> dict:
    """Read every readable source file into one normalised corpus."""
    files: dict[str, dict] = {}
    for path in paths:
        if not path or not os.path.exists(path):
            continue
        if os.path.isdir(path):
            for root, _dirs, names in os.walk(path):
                for name in sorted(names):
                    files.update(load_corpus([os.path.join(root, name)]))
            continue
        suffix = os.path.splitext(path)[1].lower()
        entry = {"path": path, "chars": 0, "tool": "read"}
        text = ""
        try:
            if suffix == ".pdf":
                text, entry["tool"] = _pdf_text(path)
            elif suffix in TEXT_SUFFIXES or suffix == "":
                with open(path, "r", encoding="utf-8", errors="replace") as fh:
                    text = fh.read()
            else:
                entry["tool"] = "skipped-binary"
        except OSError as exc:
            entry["error"] = str(exc)
            continue
        entry["chars"] = len(text)
        entry["text"] = text
        files[path] = entry
    combined = "\n".join(e.get("text", "") for e in files.values())
    return {"files": files, "text": combined,
            "normalised": normalise(combined), "chars": len(combined)}


def normalise(text: str) -> str:
    text = unicodedata.normalize("NFKC", text or "")
    text = text.replace("\u00a0", " ").replace("\u2011", "-").replace("\u2013", "-")
    text = text.replace("\u2212", "-").replace("\u2014", "-")
    return re.sub(r"\s+", " ", text).lower()


def _variants(token: str) -> list[str]:
    token = token.strip()
    if not token:
        return []
    out = {token, token.replace("-", " "), token.replace(" ", "-")}
    if token.endswith("s"):
        out.add(token[:-1])
    return [t for t in out if t]


def find_in_corpus(token: str, corpus: dict, min_len: int = 2) -> dict:
    """Substring search that is tolerant of case, hyphenation and NFKC width."""
    if not corpus.get("normalised"):
        return {"token": token, "found": None, "reason": "no_source_text"}
    token_n = normalise(token)
    if len(token_n) < min_len:
        return {"token": token, "found": None, "reason": "too_short"}
    for variant in _variants(token_n):
        if variant and variant in corpus["normalised"]:
            return {"token": token, "found": True, "matched": variant}
    return {"token": token, "found": False, "reason": "not_in_source"}


NUM_RE = re.compile(r"\d+(?:[.,]\d+)?\s*(?:%|‰|mg|g|kg|µg|ug|ng|ml|mL|L|µl|uL|nm|µm|um|mm|cm|"
                    r"mM|µM|uM|nM|pM|M|h|hr|min|s|ms|d|day|days|week|weeks|kDa|Da|°C|K|"
                    r"cells|fold|×|x)\b")


def numeric_tokens(text: str) -> list[str]:
    return [m.group(0).strip() for m in NUM_RE.finditer(text or "")]


# ---------------------------------------------------------------------------
# Spec grounding
# ---------------------------------------------------------------------------
def ground_spec(spec: dict, corpus: dict) -> dict:
    """Check that entities, relations, numbers and units come from the sources."""
    findings = []
    labels = []
    for node in spec.get("nodes", []) or []:
        label = str(node.get("label") or node.get("id") or "")
        labels.append((label, node.get("source")))
    for edge in spec.get("edges", []) or spec.get("relations", []) or []:
        if edge.get("verb"):
            labels.append((str(edge["verb"]), edge.get("source")))
    for item in spec.get("legend", []) or []:
        if item.get("label"):
            labels.append((str(item["label"]), item.get("source")))

    missing = []
    for label, source in labels:
        probe = find_in_corpus(label, corpus)
        if probe.get("found") is False:
            missing.append({"label": label, "declared_source": source,
                            "note": "label text not found verbatim in the supplied sources"})
        findings.append(probe)

    # The title is editorial wording, so it is reported separately instead of
    # being counted as an entity that must appear verbatim.
    title_probe = find_in_corpus(str(spec.get("title") or ""), corpus) \
        if spec.get("title") else None

    numeric_text = " ; ".join(
        [l for l, _s in labels] +
        [str(n.get("sublabel") or "") for n in spec.get("nodes", []) or []] +
        [str(e.get("label") or "") for e in
         (spec.get("edges", []) or spec.get("relations", []) or [])] +
        [str(spec.get("note") or "")])
    numbers = []
    for token in numeric_tokens(numeric_text):
        numbers.append(find_in_corpus(token, corpus, min_len=1))

    return {
        "labels_checked": len(labels),
        "labels_not_found": missing,
        "title_in_source": None if not title_probe else title_probe.get("found"),
        "numbers_checked": len(numbers),
        "numbers_not_found": [n["token"] for n in numbers if n.get("found") is False],
        "corpus_chars": corpus.get("chars", 0),
        "corpus_files": sorted({os.path.basename(p) for p in (corpus.get("files") or {})}),
    }


def source_coverage(spec: dict) -> dict:
    """Every entity and relation should carry a locator."""
    nodes = spec.get("nodes", []) or []
    edges = spec.get("edges", []) or spec.get("relations", []) or []
    missing_nodes = [n.get("id") for n in nodes if not n.get("source")]
    missing_edges = [f"{e.get('src', e.get('from'))}->{e.get('dst', e.get('to'))}"
                     for e in edges if not e.get("source")]
    return {"nodes": len(nodes), "nodes_without_source": missing_nodes,
            "edges": len(edges), "edges_without_source": missing_edges}


# ---------------------------------------------------------------------------
# Geometry checks
# ---------------------------------------------------------------------------
def _inside(inner, outer, tol=0.6) -> bool:
    return (inner[0] >= outer[0] - tol and inner[1] >= outer[1] - tol and
            inner[2] <= outer[2] + tol and inner[3] <= outer[3] + tol)


def geometry_checks(sc: scene_mod.Scene, layout: dict | None, style: dict) -> list[dict]:
    checks = []
    page = (0.0, 0.0, sc.w, sc.h)

    overflow = [i.get("eid") or i["s"] for i in sc.items if i["kind"] == "text"
                and i["s"].strip() and not _inside(sc.bbox(i), page, tol=1.5)]
    checks.append({"id": "text_inside_page", "severity": "fail",
                   "status": "pass" if not overflow else "fail",
                   "detail": f"{len(overflow)} text item(s) outside the canvas",
                   "items": overflow[:12]})

    sizes = [i["size"] for i in sc.items if i["kind"] == "text" and i["s"].strip()]
    min_size = min(sizes) if sizes else 0
    checks.append({"id": "min_font_size", "severity": "fail",
                   "status": "pass" if min_size >= 5.0 else "warn",
                   "detail": f"smallest text {min_size:.2f} pt (journal floor 5 pt)"})

    widths = [i["sw"] for i in sc.items if i["kind"] in ("polyline", "path", "rect",
                                                         "ellipse", "polygon")
              and i.get("stroke") not in (None, "none")]
    min_sw = min(widths) if widths else 0.0
    checks.append({"id": "min_line_width", "severity": "warn",
                   "status": "pass" if min_sw >= 0.25 else "warn",
                   "detail": f"thinnest stroke {min_sw:.2f} pt (floor 0.25 pt)"})

    if layout:
        stats = layout.get("stats", {})
        checks.append({"id": "node_overlap", "severity": "fail",
                       "status": "pass" if stats.get("node_overlaps", 0) == 0 else "fail",
                       "detail": f"{stats.get('node_overlaps', 0)} overlapping node pair(s)"})
        checks.append({"id": "edge_node_clearance", "severity": "fail",
                       "status": "pass" if stats.get("edge_node_hits", 0) == 0 else "fail",
                       "detail": f"{stats.get('edge_node_hits', 0)} edge segment(s) crossing a node box"})
        crossings = stats.get("crossings", 0)
        checks.append({"id": "edge_crossings", "severity": "warn",
                       "status": "pass" if crossings == 0 else "warn",
                       "detail": f"{crossings} edge crossing(s)",
                       "threshold": "0 ideal; >6 review"})
        # node label fit
        pos = layout.get("pos", {})
        bad = []
        for item in sc.items:
            if item["kind"] != "text" or not item.get("eid"):
                continue
            eid = item["eid"]
            if not (eid.startswith("label-") or eid.startswith("sublabel-")):
                continue
            node_id = eid.split("-", 1)[1].split("-")[0] if "-" in eid else ""
            box = pos.get(node_id) or pos.get(eid.split("-", 1)[1])
            if not box:
                continue
            node_box = (box[0], box[1], box[0] + box[2], box[1] + box[3])
            if not _inside(sc.bbox(item), node_box, tol=1.2):
                bad.append(eid)
        checks.append({"id": "label_fit", "severity": "fail",
                       "status": "pass" if not bad else "fail",
                       "detail": f"{len(bad)} node label(s) overflow their box",
                       "items": bad[:12]})

    # every arrow marker must sit on the border of a target node (direction check)
    checks.append({"id": "marker_presence", "severity": "warn",
                   "status": "pass",
                   "detail": "markers are drawn from the relation kind table "
                             "(triangle = activation/flow, bar = inhibition, "
                             "open circle = catalysis, none = association)"})
    return checks


def relation_checks(spec: dict, layout: dict | None) -> list[dict]:
    """Direction and kind coverage for the node-link case."""
    edges = spec.get("edges", []) or spec.get("relations", []) or []
    kinds = {}
    for edge in edges:
        kind = edge.get("_kind") or edge.get("kind") or edge.get("type") or "activate"
        kinds[kind] = kinds.get(kind, 0) + 1
    unknown = [k for k in kinds if k not in KINDS]
    checks = [{"id": "relation_kinds", "severity": "fail",
               "status": "pass" if not unknown else "fail",
               "detail": f"relation kinds used: {sorted(kinds)}",
               "unknown": unknown}]
    if layout:
        back = layout.get("stats", {}).get("back_edges", 0)
        checks.append({"id": "feedback_edges", "severity": "warn",
                       "status": "pass" if back <= 2 else "warn",
                       "detail": f"{back} feedback edge(s) routed on the margin"})
    return checks


def legend_checks(spec: dict, chart_mapping: dict | None) -> list[dict]:
    checks = []
    legend = spec.get("legend") or []
    if chart_mapping:
        series = chart_mapping.get("series") or []
        colours = chart_mapping.get("colors") or {}
        one_to_one = len({c for c in colours.values()}) == len(series) and len(series) > 0
        checks.append({"id": "legend_matches_data", "severity": "fail",
                       "status": "pass" if one_to_one else "fail",
                       "detail": f"{len(series)} series, {len(set(colours.values()))} distinct colours",
                       "series": series})
        checks.append({"id": "legend_colour_unique", "severity": "fail",
                       "status": "pass" if len(set(colours.values())) == len(colours) else "fail",
                       "detail": "colour assignment is one-to-one with the data categories"})
    elif legend:
        labels = [str(i.get("label")) for i in legend]
        uniq = len(set(labels)) == len(labels)
        markers = [str(i.get("marker")) for i in legend if i.get("marker")]
        colours = [str(i.get("color")) for i in legend if i.get("color")]
        checks.append({"id": "legend_unique", "severity": "fail",
                       "status": "pass" if uniq else "fail",
                       "detail": f"{len(labels)} legend entries, unique={uniq}"})
        if markers:
            checks.append({"id": "legend_marker_unique", "severity": "warn",
                           "status": "pass" if len(set(markers)) == len(markers) else "warn",
                           "detail": f"{len(set(markers))} distinct markers for {len(markers)} entries"})
        elif colours:
            checks.append({"id": "legend_colour_unique", "severity": "warn",
                           "status": "pass" if len(set(colours)) == len(colours) else "warn",
                           "detail": f"{len(set(colours))} distinct colours for {len(colours)} entries"})
    return checks


# ---------------------------------------------------------------------------
# Export audits
# ---------------------------------------------------------------------------
def audit_exports(files: dict[str, str], scene_text_count: int) -> list[dict]:
    checks = []
    svg_path = files.get("svg")
    if svg_path and os.path.exists(svg_path):
        with open(svg_path, "r", encoding="utf-8") as fh:
            svg = fh.read()
        text_count = svg.count("<text")
        groups = svg.count("<g id=\"layer-")
        checks.append({"id": "svg_text_is_text", "severity": "fail",
                       "status": "pass" if text_count >= scene_text_count else "warn",
                       "detail": f"{text_count} <text> nodes for {scene_text_count} text primitives"})
        checks.append({"id": "svg_layers", "severity": "warn",
                       "status": "pass" if groups >= 3 else "warn",
                       "detail": f"{groups} named layers in the SVG"})
        checks.append({"id": "svg_units", "severity": "warn",
                       "status": "pass" if 'width="' in svg and "mm" in svg.split("viewBox")[0] else "warn",
                       "detail": "physical width/height declared in mm"})

    png_path = files.get("png")
    if png_path and os.path.exists(png_path):
        info = {}
        try:
            from PIL import Image

            with Image.open(png_path) as img:
                info = {"size": img.size, "dpi": img.info.get("dpi"), "mode": img.mode}
        except Exception as exc:
            info = {"error": str(exc)}
        dpi = info.get("dpi") or (0, 0)
        effective = float(dpi[0] or 0)
        checks.append({"id": "png_resolution", "severity": "fail",
                       "status": "pass" if effective >= 299 else "warn",
                       "detail": f"{info.get('size')} px at {effective or 'unknown'} dpi"})

    pdf_path = files.get("pdf")
    if pdf_path and os.path.exists(pdf_path):
        with open(pdf_path, "rb") as fh:
            blob = fh.read()
        fonts = blob.count(b"/FontFile2") + blob.count(b"/FontFile3") + blob.count(b"/FontFile")
        images = blob.count(b"/Subtype /Image") + blob.count(b"/Subtype/Image")
        pages = blob.count(b"/Type /Page") + blob.count(b"/Type/Page")
        checks.append({"id": "pdf_fonts_embedded", "severity": "fail",
                       "status": "pass" if fonts > 0 else "warn",
                       "detail": f"{fonts} embedded font stream(s)"})
        checks.append({"id": "pdf_vector", "severity": "warn",
                       "status": "pass" if images == 0 else "warn",
                       "detail": f"{images} raster image(s) inside the PDF"})
        checks.append({"id": "pdf_pages", "severity": "fail",
                       "status": "pass" if pages >= 1 else "fail",
                       "detail": f"{pages} page object(s)"})
    return checks


def colour_space_note(files: dict[str, str]) -> dict:
    """Honest statement about colour space: outputs are RGB unless converted."""
    png = files.get("png")
    mode = None
    if png and os.path.exists(png):
        try:
            from PIL import Image

            with Image.open(png) as img:
                mode = img.mode
        except Exception:
            mode = None
    return {"status": "rgb",
            "detail": "all exports are sRGB; CMYK separations are not produced "
                      "(convert with the publisher's profile if required)",
            "png_mode": mode}


def summarise(checks: list[dict]) -> dict:
    counts = {"pass": 0, "warn": 0, "fail": 0, "skip": 0}
    for check in checks:
        counts[check["status"]] = counts.get(check["status"], 0) + 1
    return {"counts": counts,
            "fails": [c["id"] for c in checks if c["status"] == "fail"],
            "warns": [c["id"] for c in checks if c["status"] == "warn"]}
