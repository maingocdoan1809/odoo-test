"""Add results to the source workbook and append a summary and evidence sheets."""
import time
from collections import Counter
from pathlib import Path

from . import paths, store, workbook

IMG_W = 960                     # pictures scaled to half of the 1920 px viewport


def _sheet_name(wb, cid):
    base = "".join(ch for ch in cid if ch not in "[]:*?/\\")[:28] or "case"
    name, i = base, 1
    while name in wb.sheetnames:
        i += 1
        name = f"{base[:25]}~{i}"
    return name


def write(sid, out=None):
    from openpyxl.drawing.image import Image
    from openpyxl.styles import Alignment, Font, PatternFill

    sess = store.session(sid)
    cases = [c for c in store.cases(sid) if c["selected"]]
    events = store.events(sid)
    elapsed = {e["case_id"]: e["data"]["seconds"] for e in events if e["kind"] == "case_timing"}
    results = {}
    for c in cases:
        r = c["result"] or {}
        note = r.get("error") or ""
        if r.get("error_class") and c["verdict"] in ("FAIL", "BLOCKED"):
            note = f"[{r['error_class']}] {note}"
        if r.get("warnings"):
            note = (note + f" | {len(r['warnings'])} warning(s): " + "; ".join(w["text"][:80] for w in r["warnings"][:3])).strip(" |")
        if r.get("review"):
            note = (note + f" | review {r['review']['status']}: {r['review'].get('reason', '')}").strip(" |")
        if r.get("agent_judgement"):
            note = (note + " | " + r["agent_judgement"]).strip(" |")
        rpc = "; ".join(f"{w['op']} {w['model']}" + (f" x{w['count']}" if w.get("count") else "") for w in r.get("rpc_writes", []))
        free = "; ".join(f"o.free {f['action']} (step {f.get('step')}): {f['why']}" for f in r.get("free", []))
        rpc = (rpc + " | " + free).strip(" |") if free else rpc
        warnings = "\n".join(f"step {f.get('step')} {f['code']} ({f['field']}): {f['message']}" for f in r.get("findings", []))
        results[c["id"]] = {"sheet": c["raw"]["sheet"], "row": c["raw"].get("row"), "result_cell": c["raw"].get("result_cell"), "verdict": c["verdict"] or "", "note": note[:1000],
                            "evidence": f"sheet {c['id'][:28]}", "rpc": rpc, "at": time.strftime("%Y-%m-%d %H:%M"), "warnings": warnings[:1500]}
    wb = workbook.write_results(sess["workbook"], None, results)
    bold = Font(bold=True)
    wrap = Alignment(wrap_text=True, vertical="top")
    fills = {"PASS": "C6EFCE", "FAIL": "FFC7CE", "BLOCKED": "FFEB9C", "ERROR": "FFEB9C"}
    summary = wb.create_sheet(_sheet_name(wb, "oqa summary"), 0)
    summary.append(["Case", "Title", "Verdict", "Replay (new data)", "Seconds", "Fixes", "Note"]
                   + (["Seconds incl. replay"] if elapsed else []))
    for cell in summary[1]:
        cell.font = bold
    for c in cases:
        r = c["result"] or {}
        secs = round((c["finished"] or 0) - (c["started"] or 0), 1) if c["finished"] and c["started"] else ""
        summary.append([c["id"], c["raw"].get("title", ""), (f"{c['verdict']} ({r['error_class']})" if r.get("error_class") and c["verdict"] in ("FAIL", "BLOCKED") else c["verdict"] or ""), (c["replay"] or {}).get("status", ""), secs,
                        r.get("fixes", ""), results[c["id"]]["note"][:300]] + ([elapsed.get(c["id"])] if elapsed else []))
        v = c["verdict"]
        if v in fills:
            summary.cell(summary.max_row, 3).fill = PatternFill("solid", fgColor=fills[v])
    summary.column_dimensions["B"].width = 50
    summary.column_dimensions["G"].width = 80
    summary.append([])
    summary.append(["Phase", "Commands", "Command errors", "Error %", "Expectation failures", "Blocked commands",
                    "Fixture gaps", "Execution errors outside commands", "Attempts without measurements"])
    for phase, counts in summarize_commands(events).items():
        summary.append([phase, counts["total"], counts.get("error", 0), counts["error_pct"],
                        counts.get("expectation_failed", 0), counts.get("blocked", 0),
                        counts.get("fixture_needed", 0), counts.get("execution_errors", 0), counts.get("unmeasured_attempts", 0)])
    for c in cases:
        r = c["result"]
        if not r:
            continue
        ws = wb.create_sheet(_sheet_name(wb, c["id"]))
        ws.append([f"{c['id']} · {c['raw'].get('title', '')}"])
        ws["A1"].font = Font(bold=True, size=13)
        ws.append([f"Verdict: {c['verdict']}", f"Replay: {(c['replay'] or {}).get('status', '')}", r.get("error", "")[:500]])
        ws.append([])
        steps = {s["n"]: s for s in (c["analysis"] or {}).get("steps", [])}
        row = 4
        for s in r.get("steps", []):
            plan = steps.get(s["n"], {})
            o = plan.get("oracle") or {}
            ws.cell(row, 1, f"Step {s['n']}").font = bold
            ws.cell(row, 2, s["status"]).fill = PatternFill("solid", fgColor=fills.get(s["status"], "FFFFFF"))
            ws.cell(row, 3, plan.get("action", s.get("title", ""))).alignment = wrap
            row += 1
            ws.cell(row, 2, "Expected").font = bold
            ws.cell(row, 3, f"{plan.get('expected', '')}\nBasis: {o.get('source', '')} {o.get('ref', '')} \"{o.get('quote', '')}\"").alignment = wrap
            row += 1
            ws.cell(row, 2, "Checks").font = bold
            ws.cell(row, 3, "\n".join(ch["detail"] for ch in s.get("checks", [])) + (f"\n{s.get('error')}" if s.get("error") else "")).alignment = wrap
            row += 1
            for ev in s.get("evidence", []):
                p = Path(ev["path"])
                if not p.is_file():
                    continue
                ws.cell(row, 3, ev.get("caption", ""))
                img = Image(str(p))
                ratio = IMG_W / img.width
                img.width, img.height = IMG_W, int(img.height * ratio)
                ws.add_image(img, f"C{row + 1}")
                row += int(img.height / 20) + 3
            row += 1
        ws.column_dimensions["A"].width = 10
        ws.column_dimensions["B"].width = 12
        ws.column_dimensions["C"].width = 140
    out = Path(out or Path(sess["workbook"]).with_name(f"{Path(sess['workbook']).stem}.result-{sid}.xlsx"))
    wb.save(out)
    store.update_session_data(sid, report=str(out))
    store.event(sid, "report", data={"path": str(out)})
    return out


def write_scripts_zip(ws, out):
    import zipfile
    lib = paths.ws_dir(ws) / "scripts"
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as z:
        for f in sorted(lib.glob("*.py")):
            z.write(f, f"scripts/{f.name}")
    return out


def summarize_commands(events):
    """Keep live and replay counts separate, including failures outside a recorded command."""
    counts = {"run": Counter(), "replay": Counter()}
    for event in events:
        kind, data = event["kind"], event["data"]
        if kind not in counts:
            continue
        measured = data.get("commands") or {}
        counts[kind].update(measured)
        if not measured:
            counts[kind]["unmeasured_attempts"] += 1
        if (data.get("attempt_status") or data.get("verdict") or data.get("status")) == "ERROR" and not measured.get("error"):
            counts[kind]["execution_errors"] += 1
    summary = {}
    for kind, count in counts.items():
        total = sum(count[key] for key in ("ok", "error", "expectation_failed", "blocked", "fixture_needed"))
        summary[kind] = dict(count, total=total, error_pct=round(100 * count["error"] / total, 2) if total else None)
    return summary
