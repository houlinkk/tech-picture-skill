#!/usr/bin/env python3
"""figforge - source-grounded scientific figure compiler.

Turn a small structured spec (entities, relations, data tables) into a layered,
editable vector figure plus journal-ready exports and an audit trail.

Usage
-----
  python figforge.py draft  --case /input/case.json --out /app/work/spec.draft.json
  python figforge.py build  --case /input/case.json --spec /app/work/spec.json --out /app/output
  python figforge.py edit   --spec /app/work/spec.json --out /app/output --ops /app/work/ops.json
  python figforge.py check  --out /app/output
  python figforge.py demo   --out ./example

The tool never invents entities: every label is checked against the supplied
sources and unmatched labels are reported, not silently accepted.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import sys
import traceback

HERE = os.path.dirname(os.path.abspath(__file__))
if HERE not in sys.path:
    sys.path.insert(0, HERE)

from figforge import audit, chartdata, graph, ingest  # noqa: E402
from figforge import scene as scene_mod  # noqa: E402
from figforge.scene import PT_PER_MM, Scene, mm  # noqa: E402

PRESETS = {
    "nature": {"width_mm": 180.0, "label_size": 6.4, "axis_label_size": 6.0,
               "tick_size": 5.6, "edge_sw": 0.8, "margin": 12, "gap_x": 14, "gap_y": 28},
    "elsevier": {"width_mm": 180.0, "label_size": 7.2, "axis_label_size": 7.0,
                 "tick_size": 6.4, "edge_sw": 0.9, "margin": 12, "gap_x": 16, "gap_y": 30},
    "acs": {"width_mm": 165.0, "label_size": 7.0, "axis_label_size": 6.8,
            "tick_size": 6.2, "edge_sw": 0.9, "margin": 12, "gap_x": 15, "gap_y": 29},
    "thesis": {"width_mm": 170.0, "label_size": 8.0, "axis_label_size": 7.6,
               "tick_size": 7.0, "edge_sw": 1.0, "margin": 14, "gap_x": 18, "gap_y": 32},
}

DEFAULTS = {
    "width_mm": 180.0, "height_mm": None, "label_size": 6.8, "sub_size": 5.6,
    "edge_label_size": 5.4, "axis_label_size": 6.2, "tick_size": 5.6,
    "legend_size": 5.8, "note_size": 5.0, "panel_size": 9.0,
    "edge_sw": 0.9, "margin": 12.0, "gap_x": 16.0, "gap_y": 30.0,
    "pad_x": 7.0, "pad_y": 5.0, "min_node_w": 46.0, "min_node_h": 24.0,
    "max_label_width": 96.0, "chart_width_mm": 89.0, "chart_height_mm": 55.0,
    "palette": ["#0072B2", "#D55E00", "#009E73", "#CC79A7", "#E69F00",
                "#56B4E9", "#F0E442", "#000000", "#8C8C8C"],
}


def style_for(preset: str | None, overrides: dict | None = None) -> dict:
    style = dict(DEFAULTS)
    if preset:
        style.update(PRESETS.get(preset, {}))
    for key, value in (overrides or {}).items():
        if value is not None:
            style[key] = value
    return style


def load_json(path: str) -> dict:
    with open(path, "r", encoding="utf-8") as fh:
        return json.load(fh)


def write_json(path: str, payload) -> None:
    os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
    with open(path, "w", encoding="utf-8") as fh:
        json.dump(payload, fh, ensure_ascii=False, indent=2, sort_keys=False)
        fh.write("\n")


# ---------------------------------------------------------------------------
# Rendering pipeline
# ---------------------------------------------------------------------------
def render_only(spec: dict, style: dict, case_path: str | None = None,
                panel: str | None = None) -> dict:
    """Render a spec into a Scene without touching the filesystem."""
    figure = spec.get("figure") or {}
    kind = (figure.get("type") or spec.get("type") or "mechanism").lower()

    if kind in ("chart", "graph", "plot", "bar", "line") and spec.get("chart"):
        chart_spec = dict(spec["chart"])
        if not chart_spec.get("rows") and chart_spec.get("table"):
            table_path = chart_spec["table"]
            if not os.path.isabs(table_path) and case_path:
                candidate = os.path.join(os.path.dirname(os.path.abspath(case_path)), table_path)
                if os.path.exists(candidate):
                    table_path = candidate
            chart_spec["rows"] = chartdata.load_table(table_path)
            chart_spec.setdefault("source_table", os.path.relpath(
                table_path, os.path.dirname(os.path.abspath(case_path)) if case_path else "."))
        chart_spec.setdefault("source_table", spec.get("source_table", ""))
        if panel:
            chart_spec["panel"] = chart_spec.get("panel") or panel
        sc, mapping = chartdata.render_chart(chart_spec, style)
        layout = None
        relation_report = []
    else:
        if panel and not spec.get("panel"):
            spec = dict(spec, panel=panel)
        sc, layout = graph.render_graph(spec, style)
        mapping = None
        relation_report = audit.relation_checks(_canonicalised_edges(spec), layout)

    # panel letter for node-link figures (charts draw their own)
    if panel and layout is not None:
        sc.text(2, 10, panel, size=float(style.get("panel_size", 9)),
                anchor="start", va="baseline", weight="bold", fill="#1A1A1A",
                layer="labels", eid="panel-label")
    return {"scene": sc, "layout": layout, "mapping": mapping,
            "relation_report": relation_report, "kind": kind}


def build_figure(spec: dict, style: dict, out_dir: str, formats: list[str],
                 dpi: int, case_id: str, case_path: str | None,
                 corpus: dict | None, panel: str | None = None,
                 preview: bool = True) -> dict:
    os.makedirs(out_dir, exist_ok=True)
    rendered = render_only(spec, style, case_path, panel)
    sc, layout, mapping = rendered["scene"], rendered["layout"], rendered["mapping"]
    relation_report = rendered["relation_report"]
    kind = rendered["kind"]

    sc.finalize(margin=mm(2))
    files, export_records, preview = write_exports(sc, out_dir, formats, dpi, preview=preview)

    text_primitives = sum(1 for i in sc.items if i["kind"] == "text" and i["s"].strip())
    checks = audit.geometry_checks(sc, layout, style)
    checks += relation_report
    checks += audit.legend_checks(spec, mapping)
    checks += audit.audit_exports({"svg": files["svg"], "png": files.get("png"),
                                   "pdf": files.get("pdf"), "tiff": files.get("tiff")},
                                  text_primitives)
    coverage = audit.source_coverage(spec)
    grounding = audit.ground_spec(spec, corpus or {"normalised": "", "chars": 0, "files": {}})
    spec_issues = (layout or {}).get("issues") or []
    checks.append({"id": "spec_integrity", "severity": "fail",
                   "status": "pass" if not spec_issues else "warn",
                   "detail": (f"{len(spec_issues)} spec problem(s) repaired or dropped"
                              if spec_issues else "every edge resolved to declared nodes"),
                   "items": spec_issues[:8]})
    strict = bool(spec.get("strict_grounding"))
    unverified = [m["label"] for m in grounding["labels_not_found"]]
    checks.append({"id": "label_grounding", "severity": "fail" if strict else "warn",
                   "status": ("pass" if not unverified else ("fail" if strict else "warn")),
                   "detail": (f"{len(unverified)} label(s) not found verbatim in the sources"
                              + (f": {unverified[:8]}" if unverified else "")),
                   "policy": "strict" if strict else "advisory (set strict_grounding to block)"})
    checks.append({"id": "number_grounding", "severity": "warn",
                   "status": "pass" if not grounding["numbers_not_found"] else "warn",
                   "detail": (f"{grounding['numbers_checked']} numeric token(s) checked, "
                              f"{len(grounding['numbers_not_found'])} unverified"),
                   "items": grounding["numbers_not_found"][:8]})
    checks.append({"id": "source_locators", "severity": "warn",
                   "status": "pass" if not (coverage["nodes_without_source"] or
                                            coverage["edges_without_source"]) else "warn",
                   "detail": (f"{coverage['nodes']} entities, {coverage['edges']} relations; "
                              f"missing locator: {len(coverage['nodes_without_source'])} / "
                              f"{len(coverage['edges_without_source'])}")})
    font = scene_mod.resolve_font()
    checks.append({"id": "font_available", "severity": "warn",
                   "status": "pass" if font.get("available") else "warn",
                   "detail": f"requested {font['requested']}, resolved {font['resolved']}"})
    colour = audit.colour_space_note({"png": files.get("png")})
    summary = audit.summarise(checks)

    return {"scene": sc, "layout": layout, "mapping": mapping, "files": files,
            "exports": export_records, "checks": checks, "summary": summary,
            "coverage": coverage, "grounding": grounding, "font": font,
            "colour": colour, "kind": kind, "preview": preview,
            "text_primitives": text_primitives}


def write_exports(sc, out_dir: str, formats: list[str], dpi: int,
                  preview: bool = True) -> tuple[dict, list[dict], str]:
    """Write SVG/PNG/PDF/TIFF plus the inspection preview.

    Returns (files, records, preview). ``preview=False`` skips preview.png so an
    example directory can stay text-only (the Skill package forbids binaries).
    """
    os.makedirs(out_dir, exist_ok=True)
    files = {"svg": os.path.join(out_dir, "figure.svg")}
    if "png" in formats:
        files["png"] = os.path.join(out_dir, "figure.png")
    if "pdf" in formats:
        files["pdf"] = os.path.join(out_dir, "figure.pdf")
    if "tiff" in formats:
        files["tiff"] = os.path.join(out_dir, "figure.tiff")

    with open(files["svg"], "w", encoding="utf-8") as fh:
        fh.write(sc.to_svg())

    size_mm = [round(sc.w / PT_PER_MM, 2), round(sc.h / PT_PER_MM, 2)]
    records = [{
        "format": "svg", "path": "figure.svg",
        "role": "editable vector source (layered, live text)",
        "bytes": os.path.getsize(files["svg"]),
        "sha256": scene_mod.sha256(files["svg"]),
        "size_mm": size_mm,
    }]
    for fmt in ("png", "pdf", "tiff"):
        path = files.get(fmt)
        if not path:
            continue
        record = scene_mod.save_vector_or_raster(sc, path, dpi=dpi, fmt=fmt)
        records.append({
            "format": fmt, "path": os.path.basename(path),
            "role": {"png": "raster preview and submission figure",
                     "pdf": "vector submission file",
                     "tiff": "raster submission file"}[fmt],
            "bytes": os.path.getsize(path),
            "sha256": scene_mod.sha256(path),
            "pixel_size": record.get("pixel_size"),
            "dpi": record.get("dpi"),
            "backend": record.get("backend", "matplotlib"),
            "size_mm": size_mm,
        })
    if preview:
        preview = os.path.join(out_dir, "preview.png")
        scene_mod.save_vector_or_raster(sc, preview, dpi=min(dpi, 220), fmt="png")
    else:
        preview = ""
    return files, records, preview


def _canonicalised_edges(spec: dict) -> dict:
    edges = []
    for edge in spec.get("edges", []) or spec.get("relations", []) or []:
        item = dict(edge)
        item["_kind"] = graph.canonical_kind(
            edge.get("kind") or edge.get("type") or edge.get("verb") or "",
            default="activate")
        edges.append(item)
    return {"edges": edges}


# ---------------------------------------------------------------------------
# result.json
# ---------------------------------------------------------------------------
CONTRACT_RULES = [
    ("case_id", ("case_id", "caseid", "case")),
    ("status", ("status", "state", "outcome")),
    ("checks", ("check", "verif", "audit", "validat", "compliance", "export_check")),
    ("uncertainty", ("limitation", "uncertain", "caveat", "risk", "unknown", "gap")),
    ("change_record", ("change", "revision", "history", "edit", "version")),
    ("relations", ("relation", "edge", "link", "interaction", "direction")),
    ("elements", ("entity", "entities", "element", "node", "component", "part", "actor")),
    ("legend", ("legend", "key", "symbol")),
    ("data_mapping", ("data_map", "mapping", "datamap")),
    ("sources", ("source", "provenance", "evidence", "citation", "locator")),
    ("outputs", ("output", "figure", "artifact", "file", "deliverable", "export")),
    ("summary", ("summary", "abstract", "note")),
]

CONTRACT_ALIASES = {"case_id": "case_id", "status": "status", "outputs": "outputs",
                    "elements": "elements", "relations": "relations",
                    "legend": "legend", "data_mapping": "data_mapping",
                    "checks": "checks", "sources": "sources",
                    "uncertainty": "uncertainty", "change_record": "change_record",
                    "summary": "summary", "notes": "notes"}


def _resolve_field(field: str) -> tuple[str | None, str | None]:
    """Map a contract field name onto a payload key using ordered rules."""
    key = re.sub(r"[^a-z0-9]+", "_", str(field).lower()).strip("_")
    direct = CONTRACT_ALIASES.get(key)
    if direct:
        return direct, "exact"
    for payload_key, patterns in CONTRACT_RULES:
        for pattern in patterns:
            if pattern in key:
                return payload_key, f"pattern:{pattern}"
    return None, None


def echo_contract(contract, payload: dict) -> dict:
    """Return {field: {"value": ..., "source": ...}} for every contract field.

    Contract field names are free text in the case file, so each one is resolved
    against the payload through an ordered rule table. Unmatched fields are
    reported as unproduced rather than filled with a guess.
    """
    fields: list[str] = []
    if isinstance(contract, dict):
        fields = [str(k) for k in contract.keys()]
    elif isinstance(contract, list):
        for item in contract:
            if isinstance(item, str):
                fields.append(item)
            elif isinstance(item, dict):
                name = item.get("field") or item.get("name") or item.get("key")
                if name:
                    fields.append(str(name))
    echoed = {}
    for field in fields:
        key, how = _resolve_field(field)
        if key and key in payload and payload[key] not in (None, [], {}):
            echoed[field] = {"value": payload[key], "source": f"figforge ({how})"}
        else:
            echoed[field] = {"value": None, "source": "not_produced",
                             "note": "field not produced by this run; see uncertainty"}
    return echoed


def assemble_result(build: dict, spec: dict, case_id: str, case_path: str | None,
                    case: dict | None, status: str, notes: list[str],
                    edited: list[dict] | None = None) -> dict:
    summary = build["summary"]
    checks_public = [{k: v for k, v in c.items() if k != "items"} | (
        {"items": c["items"][:8]} if c.get("items") else {}) for c in build["checks"]]
    uncertainty = []
    if summary["fails"]:
        uncertainty.append({"kind": "failed_check", "detail": summary["fails"],
                            "impact": "figure may not meet the stated standard"})
    if build["grounding"]["labels_not_found"]:
        uncertainty.append({
            "kind": "label_not_in_source",
            "detail": build["grounding"]["labels_not_found"],
            "impact": "these labels could not be matched verbatim to the supplied "
                      "sources; confirm before publication"})
    if build["coverage"]["nodes_without_source"] or build["coverage"]["edges_without_source"]:
        uncertainty.append({"kind": "missing_source_locator",
                            "detail": {"nodes": build["coverage"]["nodes_without_source"],
                                       "edges": build["coverage"]["edges_without_source"]},
                            "impact": "traceability incomplete for these elements"})
    if not build["grounding"].get("corpus_chars"):
        uncertainty.append({"kind": "no_source_text",
                            "detail": "no readable source text was found under the case input",
                            "impact": "grounding checks were skipped; labels are unverified"})

    contract = (case or {}).get("output_contract") or (case or {}).get("outputContract") or {}
    payload = {
        "case_id": case_id,
        "status": status,
        "figure_type": build["kind"],
        "canvas_mm": [round(build["scene"].w / PT_PER_MM, 2),
                      round(build["scene"].h / PT_PER_MM, 2)],
        "outputs": {
            "editable_source": {
                "spec": "spec.normalized.json",
                "svg": "figure.svg",
                "layers": "figure.svg carries named layers (regions/nodes/edges/"
                          "arrows/labels/legend) and live text",
            },
            "exports": build["exports"],
            "preview": "preview.png",
        },
        "elements": [{
            "id": n.get("id"), "label": n.get("label"), "type": n.get("kind", "process"),
            "sources": [{"locator": n.get("source"), "quote": n.get("quote", "")}]
            if n.get("source") else [],
        } for n in spec.get("nodes", []) or []],
        "relations": [{
            "from": e.get("src", e.get("from")), "to": e.get("dst", e.get("to")),
            "kind": graph.canonical_kind(e.get("kind") or e.get("type") or e.get("verb") or ""),
            "verb": e.get("verb", ""), "direction": "upstream->downstream",
            "evidence": e.get("source", ""),
        } for e in (spec.get("edges", []) or spec.get("relations", []) or [])],
        "legend": spec.get("legend", []) or (
            [{"label": s, "color": c} for s, c in (build["mapping"] or {}).get("colors", {}).items()]
            if build["mapping"] else []),
        "data_mapping": build["mapping"],
        "checks": {"summary": summary, "items": checks_public},
        "sources": {
            "case": case_path,
            "corpus_files": build["grounding"].get("corpus_files", []),
            "corpus_chars": build["grounding"].get("chars", 0) or build["grounding"].get("corpus_chars", 0),
            "grounding": build["grounding"],
        },
        "uncertainty": uncertainty,
        "change_record": {
            "spec_sha256": scene_mod.sha256(os.path.join(
                os.path.dirname(build["files"]["svg"]), "spec.normalized.json"))
            if os.path.exists(os.path.join(os.path.dirname(build["files"]["svg"]),
                                           "spec.normalized.json")) else None,
            "edits": edited or [],
            "generator": "figforge 1.0.0",
        },
        "notes": notes,
    }
    if contract:
        payload["output_contract"] = echo_contract(contract, payload)
    return payload


# ---------------------------------------------------------------------------
# Commands
# ---------------------------------------------------------------------------
def cmd_build(args) -> int:
    spec = load_json(args.spec)
    style = style_for(args.preset, {
        "width_mm": args.width_mm, "label_size": args.label_size,
        "gap_x": args.gap_x, "gap_y": args.gap_y})
    case, case_path = {}, args.case
    if args.case and os.path.exists(args.case):
        case = ingest.read_case(args.case)
    case_id = (spec.get("case_id") or case.get("case_id") or case.get("id")
               or os.path.basename(os.path.dirname(os.path.abspath(args.out))) or "case")
    corpus = ingest.corpus_for_case(case, case_path, spec) if not args.no_grounding else \
        {"normalised": "", "chars": 0, "files": {}}

    os.makedirs(args.out, exist_ok=True)
    write_json(os.path.join(args.out, "spec.normalized.json"), spec)
    formats = [f.strip().lower() for f in args.formats.split(",") if f.strip()]
    status = "ok"
    notes = []
    try:
        build = build_figure(spec, style, args.out, formats, args.dpi, case_id,
                             case_path, corpus, panel=args.panel)
    except Exception as exc:
        traceback.print_exc()
        payload = {"case_id": case_id, "status": "failed",
                   "error": f"{type(exc).__name__}: {exc}",
                   "uncertainty": [{"kind": "render_failure", "detail": str(exc)}],
                   "notes": ["rendering aborted; no figure claim is made"]}
        write_json(os.path.join(args.out, "result.json"), payload)
        return 2

    if build["summary"]["fails"]:
        status = "partial"
        notes.append("one or more blocking checks failed; see checks.summary.fails")
    if not corpus.get("chars"):
        notes.append("no source text available for grounding checks")
    payload = assemble_result(build, spec, case_id, case_path, case, status, notes)
    write_json(os.path.join(args.out, "result.json"), payload)
    write_json(os.path.join(args.out, "check_report.json"),
               {"summary": build["summary"], "checks": build["checks"],
                "font": build["font"], "colour_space": build["colour"]})
    _console(build, args.out)
    return 0 if status == "ok" else 3


def cmd_edit(args) -> int:
    spec = load_json(args.spec)
    ops = load_json(args.ops)
    if isinstance(ops, dict):
        ops = ops.get("ops") or [ops]
    applied, current, problems = ingest.apply_ops(spec, ops)
    style = style_for(args.preset, {"width_mm": args.width_mm})
    case = ingest.read_case(args.case) if args.case and os.path.exists(args.case) else {}
    case_id = current.get("case_id") or case.get("case_id") or "case"
    corpus = ingest.corpus_for_case(case, args.case, current) if not args.no_grounding else \
        {"normalised": "", "chars": 0, "files": {}}
    formats = [f.strip().lower() for f in args.formats.split(",") if f.strip()]
    build = build_figure(current, style, args.out, formats, args.dpi, case_id,
                         args.case, corpus, panel=args.panel)
    status = "ok" if not build["summary"]["fails"] and not problems else "partial"
    payload = assemble_result(build, current, case_id, args.case, case, status,
                              ["applied %d edit operation(s)" % len(applied)], applied)
    payload["edit_problems"] = problems
    write_json(os.path.join(args.out, "spec.normalized.json"), current)
    write_json(os.path.join(args.out, "edit_log.json"),
               {"ops_requested": ops, "applied": applied, "problems": problems})
    write_json(os.path.join(args.out, "result.json"), payload)
    write_json(os.path.join(args.out, "check_report.json"),
               {"summary": build["summary"], "checks": build["checks"],
                "font": build["font"], "colour_space": build["colour"]})
    _console(build, args.out)
    return 0 if status == "ok" else 3


def cmd_check(args) -> int:
    path = os.path.join(args.out, "check_report.json")
    if not os.path.exists(path):
        print(json.dumps({"error": f"no check_report.json in {args.out}"}))
        return 2
    report = load_json(path)
    print(json.dumps(report["summary"], ensure_ascii=False, indent=2))
    return 0 if not report["summary"]["fails"] else 3


def cmd_draft(args) -> int:
    case = ingest.read_case(args.case) if args.case and os.path.exists(args.case) else {}
    files = ingest.discover_inputs(args.input or (os.path.dirname(args.case) if args.case else "."))
    corpus = audit.load_corpus(files)
    draft = ingest.draft_spec(case, corpus, files)
    write_json(args.out, draft)
    print(json.dumps({"draft": args.out,
                      "candidate_entities": len(draft.get("_candidates", {}).get("entities", [])),
                      "source_files": list(corpus.get("files", {})),
                      "corpus_chars": corpus.get("chars", 0),
                      "next": "review candidates, fill sources, then run build"},
                     ensure_ascii=False, indent=2))
    return 0


def cmd_demo(args) -> int:
    spec = ingest.demo_spec()
    style = style_for(args.preset, {"width_mm": args.width_mm})
    corpus = {"normalised": "", "chars": 0, "files": {}}
    formats = [f.strip().lower() for f in args.formats.split(",") if f.strip()]
    build = build_figure(spec, style, args.out, formats, args.dpi,
                         "demo-example", None, corpus, panel=None, preview=False)
    payload = assemble_result(build, spec, "demo-example", None, {}, "ok",
                              ["synthetic demonstration input, not a case result"])
    write_json(os.path.join(args.out, "result.json"), payload)
    write_json(os.path.join(args.out, "spec.normalized.json"), spec)
    write_json(os.path.join(args.out, "check_report.json"),
               {"summary": build["summary"], "checks": build["checks"],
                "font": build["font"], "colour_space": build["colour"]})
    _console(build, args.out)
    return 0


def cmd_compose(args) -> int:
    """Place several finished panels on one canvas with panel letters."""
    specs = [load_json(path) for path in args.specs]
    # The composite supplies the letters, so per-panel letters are stripped to
    # avoid "A" appearing twice inside one panel.
    for spec in specs:
        spec.pop("panel", None)
        if isinstance(spec.get("chart"), dict):
            spec["chart"].pop("panel", None)
    style = style_for(args.preset, {"width_mm": args.width_mm})
    rendered = [render_only(spec, style, args.case) for spec in specs]
    scenes = []
    for item in rendered:
        item["scene"].finalize(margin=0)
        scenes.append(item["scene"])
    if not scenes:
        print(json.dumps({"error": "no panels"}, ensure_ascii=False))
        return 2
    letters = ([x.strip() for x in args.letters.split(",")] if args.letters
               else [chr(65 + i) for i in range(len(scenes))])
    gap = mm(float(args.gap_mm))
    if args.layout == "vertical":
        total_w = max(s.w for s in scenes)
        total_h = sum(s.h for s in scenes) + gap * (len(scenes) - 1)
    else:
        total_h = max(s.h for s in scenes)
        total_w = sum(s.w for s in scenes) + gap * (len(scenes) - 1)

    comp = Scene(width_mm=total_w / PT_PER_MM, height_mm=total_h / PT_PER_MM,
                 title=args.title or "composite figure",
                 meta={"kind": "composite", "panels": len(scenes)})
    cursor = 0.0
    panel_meta = []
    for idx, (scene, letter) in enumerate(zip(scenes, letters)):
        if args.layout == "vertical":
            dx, dy = (total_w - scene.w) / 2, cursor
            cursor += scene.h + gap
        else:
            dx, dy = cursor, (total_h - scene.h) / 2
            cursor += scene.w + gap
        comp.blit(scene, dx, dy, prefix=f"p{idx + 1}")
        comp.text(dx + 1, dy + float(style.get("panel_size", 9)), letter,
                  size=float(style.get("panel_size", 9)), anchor="start",
                  va="baseline", weight="bold", fill="#1A1A1A", layer="labels",
                  eid=f"panel-{letter}")
        panel_meta.append({"panel": letter, "case_id": specs[idx].get("case_id"),
                           "title": specs[idx].get("title")})
    comp.finalize(margin=mm(2))

    files, records, preview = write_exports(comp, args.out, 
                                            [f.strip() for f in args.formats.split(",")],
                                            args.dpi)
    text_primitives = sum(1 for i in comp.items if i["kind"] == "text" and i["s"].strip())
    checks = audit.geometry_checks(comp, None, style)
    checks += audit.audit_exports({"svg": files["svg"], "png": files.get("png"),
                                   "pdf": files.get("pdf")}, text_primitives)
    checks.append({"id": "font_available", "severity": "warn",
                   "status": "pass" if scene_mod.resolve_font().get("available") else "warn",
                   "detail": f"resolved {scene_mod.resolve_font().get('resolved')}"})
    summary = audit.summarise(checks)
    payload = {
        "case_id": specs[0].get("case_id") if len(specs) == 1 else "composite",
        "status": "ok" if not summary["fails"] else "partial",
        "figure_type": "composite",
        "canvas_mm": [round(comp.w / PT_PER_MM, 2), round(comp.h / PT_PER_MM, 2)],
        "panels": panel_meta,
        "outputs": {"editable_source": {"spec": "panel specs (see panels[].source_spec)",
                                        "svg": "figure.svg"},
                    "exports": records, "preview": "preview.png"},
        "checks": {"summary": summary, "items": checks},
        "uncertainty": [],
        "notes": ["composite assembled from separately rendered panels; each panel "
                  "keeps its own layer group and live text"],
    }
    write_json(os.path.join(args.out, "result.json"), payload)
    write_json(os.path.join(args.out, "check_report.json"),
               {"summary": summary, "checks": checks})
    print(json.dumps({"out": args.out,
                      "canvas_mm": payload["canvas_mm"],
                      "checks": summary["counts"], "fails": summary["fails"]},
                     ensure_ascii=False, indent=2))
    return 0 if not summary["fails"] else 3


def cmd_selftest(args) -> int:
    """Build the three fixtures end to end and report pass/fail per scenario."""
    import tempfile

    results = []
    tmp = args.out or tempfile.mkdtemp(prefix="figforge-selftest-")
    style = style_for("nature")
    corpus = {"normalised": "", "chars": 0, "files": {}}

    # 1. mechanism figure
    demo = ingest.demo_spec()
    build = build_figure(demo, style, os.path.join(tmp, "mechanism"), ["svg", "png", "pdf"],
                         300, "selftest-mechanism", None, corpus)
    results.append({"scenario": "mechanism", "fails": build["summary"]["fails"],
                    "checks": build["summary"]["counts"],
                    "svg_text": build["text_primitives"]})

    # 2. chart from a table
    table = os.path.join(tmp, "table.csv")
    os.makedirs(tmp, exist_ok=True)
    with open(table, "w", encoding="utf-8") as fh:
        fh.write("cond,group,value,err\nctrl,Vehicle,100,6\n drug,Drug,42,5\n")
    chart_spec = {"case_id": "selftest-chart", "title": "selftest chart",
                  "figure": {"type": "chart"},
                  "chart": {"kind": "bar", "table": table, "x_field": "cond",
                            "series_field": "group", "value_field": "value",
                            "error_field": "err", "y_label": "signal",
                            "unit": "% of control"}}
    build_chart = build_figure(chart_spec, style, os.path.join(tmp, "chart"),
                               ["svg", "png", "pdf"], 300, "selftest-chart", None, corpus)
    results.append({"scenario": "chart", "fails": build_chart["summary"]["fails"],
                    "checks": build_chart["summary"]["counts"],
                    "legend": (build_chart["mapping"] or {}).get("series")})

    # 3. edit that renames a node and re-renders
    applied, edited, problems = ingest.apply_ops(demo, [
        {"op": "relabel", "id": "kinase_a", "label": "Kinase A (S473)"},
        {"op": "retype", "src": "kinase_b", "dst": "phenotype", "kind": "inhibit"},
    ])
    build_edit = build_figure(edited, style, os.path.join(tmp, "edit"),
                              ["svg", "png"], 300, "selftest-edit", None, corpus)
    results.append({"scenario": "edit", "applied": len(applied), "problems": problems,
                    "fails": build_edit["summary"]["fails"]})

    ok = all(not r.get("fails") and not r.get("problems", []) for r in results)
    print(json.dumps({"selftest": "pass" if ok else "fail", "workdir": tmp,
                      "scenarios": results}, ensure_ascii=False, indent=2))
    return 0 if ok else 3


def cmd_doctor(args) -> int:
    """Report what the runtime can actually do, once, before any rendering.

    The answer is a machine-readable dict so the executing agent can decide its
    path in one call instead of discovering failures one by one: which optional
    modules are present, whether PDF/PNG/TIFF export is possible, which font is
    resolved, and whether a PDF text extractor exists.
    """
    import importlib.util
    import shutil
    import sys

    def module_version(name):
        """Detect a module without executing its import side effects.

        ``find_spec`` returns the spec when the module is importable and never
        triggers a module-level print, so it is safe for noisy libraries such as
        PyMuPDF whose ``fitz`` alias writes a deprecation line at import time.
        """
        try:
            return importlib.util.find_spec(name) and "available"
        except Exception:
            return None

    def version_of(name):
        spec = importlib.util.find_spec(name)
        if spec is None:
            return None
        try:
            mod = importlib.import_module(name)
            return getattr(mod, "__version__", "installed")
        except Exception:
            return "available"

    caps = {
        "python": sys.version.split()[0],
        "matplotlib": version_of("matplotlib"),
        "PIL": version_of("PIL"),
        "cairosvg": version_of("cairosvg"),
        "numpy": version_of("numpy"),
        "pypdf": version_of("pypdf"),
        "pymupdf": module_version("pymupdf") or module_version("fitz"),
        "pdftotext": shutil.which("pdftotext"),
    }
    font = scene_mod.resolve_font()
    exports = {
        "svg": True,
        "png": bool(caps["matplotlib"]) or bool(caps["cairosvg"]),
        "pdf": bool(caps["matplotlib"]) or bool(caps["cairosvg"]),
        "tiff": bool(caps["matplotlib"]),
        "pdf_text_extract": bool(caps["pdftotext"] or caps["pypdf"] or caps["pymupdf"]),
        "font_embedded_pdf": bool(caps["matplotlib"]),
        "font": font,
    }
    report = {"tool": "figforge", "version": "1.1.0",
              "capabilities": caps, "exports": exports,
              "skill_root": HERE}
    print(json.dumps(report, ensure_ascii=False, indent=2))
    return 0


def cmd_ingest_svg(args) -> int:
    """Import an existing SVG into a geometry-preserving spec skeleton."""
    spec = ingest.ingest_svg(args.svg, args.case_id)
    write_json(args.out, spec)
    print(json.dumps({
        "ingested": args.svg, "out": args.out,
        "nodes": len(spec.get("nodes", [])),
        "candidate_edges": len(spec.get("edges", [])),
        "review_required": spec.get("_review_required", True),
        "next": "confirm every edge direction/polarity, fill sources, then run build",
    }, ensure_ascii=False, indent=2))
    return 0


def _console(build: dict, out_dir: str) -> None:
    summary = build["summary"]
    print(json.dumps({
        "out": out_dir,
        "canvas_mm": [round(build["scene"].w / PT_PER_MM, 2),
                      round(build["scene"].h / PT_PER_MM, 2)],
        "checks": summary["counts"],
        "fails": summary["fails"],
        "warns": summary["warns"],
        "labels_not_in_source": len(build["grounding"]["labels_not_found"]),
        "font": build["font"].get("resolved"),
    }, ensure_ascii=False, indent=2))


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(prog="figforge", description=__doc__,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = parser.add_subparsers(dest="command", required=True)

    def common(p):
        p.add_argument("--out", required=True)
        p.add_argument("--preset", default="nature",
                       choices=["nature", "elsevier", "acs", "thesis"])
        p.add_argument("--width-mm", type=float, default=None)
        p.add_argument("--formats", default="svg,png,pdf,tiff")
        p.add_argument("--dpi", type=int, default=600)
        p.add_argument("--panel", default=None)
        p.add_argument("--no-grounding", action="store_true")

    p_build = sub.add_parser("build", help="render a spec into a figure")
    common(p_build)
    p_build.add_argument("--spec", required=True)
    p_build.add_argument("--case", default=None)
    p_build.add_argument("--label-size", type=float, default=None)
    p_build.add_argument("--gap-x", type=float, default=None)
    p_build.add_argument("--gap-y", type=float, default=None)
    p_build.set_defaults(func=cmd_build)

    p_edit = sub.add_parser("edit", help="apply edits to a spec and re-render")
    common(p_edit)
    p_edit.add_argument("--spec", required=True)
    p_edit.add_argument("--ops", required=True)
    p_edit.add_argument("--case", default=None)
    p_edit.set_defaults(func=cmd_edit)

    p_check = sub.add_parser("check", help="re-print the audit summary")
    p_check.add_argument("--out", required=True)
    p_check.set_defaults(func=cmd_check)

    p_draft = sub.add_parser("draft", help="scan the case input and emit a spec skeleton")
    p_draft.add_argument("--case", default=None)
    p_draft.add_argument("--input", default=None)
    p_draft.add_argument("--out", required=True)
    p_draft.set_defaults(func=cmd_draft)

    p_demo = sub.add_parser("demo", help="render the bundled synthetic example")
    common(p_demo)
    p_demo.set_defaults(func=cmd_demo)

    p_compose = sub.add_parser("compose", help="place several panels on one canvas")
    common(p_compose)
    p_compose.add_argument("--specs", nargs="+", required=True)
    p_compose.add_argument("--layout", default="vertical", choices=["vertical", "horizontal"])
    p_compose.add_argument("--letters", default=None)
    p_compose.add_argument("--gap-mm", dest="gap_mm", type=float, default=4.0)
    p_compose.add_argument("--title", default=None)
    p_compose.add_argument("--case", default=None)
    p_compose.set_defaults(func=cmd_compose)

    p_self = sub.add_parser("selftest", help="build three synthetic fixtures and check them")
    p_self.add_argument("--out", default=None)
    p_self.set_defaults(func=cmd_selftest)

    p_doctor = sub.add_parser("doctor", help="report runtime capabilities in one call")
    p_doctor.set_defaults(func=cmd_doctor)

    p_isvg = sub.add_parser("ingest-svg", help="import an existing SVG as a spec skeleton")
    p_isvg.add_argument("--svg", required=True)
    p_isvg.add_argument("--case-id", default=None)
    p_isvg.add_argument("--out", required=True)
    p_isvg.set_defaults(func=cmd_ingest_svg)

    args = parser.parse_args(argv)
    return args.func(args)


if __name__ == "__main__":
    raise SystemExit(main())
