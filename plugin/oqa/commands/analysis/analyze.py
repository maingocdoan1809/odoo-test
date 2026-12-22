"""oqa analyze read | progress | submit | answers | show."""
import json
import sys
from pathlib import Path

from ... import home, workspace
from ...errors import OqaError
from ...recipe import prepare
from ...testcase import bd_context, reader, store
from ...testcase.validate import validate
from ..output import emit


def add_parser(sub):
    group = sub.add_parser("analyze", help="read a testcase workbook and store its analysis").add_subparsers(dest="action", required=True)

    read = group.add_parser("read", help="print every sheet with merged cells resolved, and the workspace context")
    read.add_argument("file")
    read.add_argument("--ws", required=True)
    read.set_defaults(run=run_read)

    for name, help_text in (("progress", "publish the cases analysed so far"), ("submit", "check and store the final analysis")):
        submit = group.add_parser(name, help=help_text)
        submit.add_argument("file", help="analysis JSON, or - for stdin")
        submit.add_argument("--ws", required=True)
        if name == "progress":
            submit.add_argument("--total", type=int, required=True, help="total number of cases in the workbook")
        submit.set_defaults(run=run_submit)

    given = group.add_parser("answers", help="the user's answers and the cases the user chose to skip (written on the dashboard)")
    given.add_argument("id")
    given.add_argument("--ws", required=True)
    given.set_defaults(run=run_answers)

    show = group.add_parser("show", help="print a stored analysis")
    show.add_argument("id")
    show.add_argument("--ws", required=True)
    show.set_defaults(run=run_show)


def context_lines(ws, design):
    """What the agent needs besides the cells: language, sitemap files, Basic Design folders."""
    data = workspace.load(ws)
    lines = [f"== context for workspace {ws}", f"language: {data['lang']}"]
    maps = sorted(home.workspace_dir(ws).glob("sitemap.*.json"))
    lines += [f"sitemap: {m}" for m in maps] or [f"sitemap: none yet (run: oqa workspace sitemap {ws})"]
    lines += [f"basic design: {root}" for root in data["bd_roots"]] or ["basic design: none registered"]
    lines += [f"BD {r['state']}: {r['path']}  pending: {', '.join(r['pending'])}" for r in design["pending"]]
    lines += [f"BD page: {p['screen']}  {p['model']}  {p['action']}  {p['path']}" for p in design["pages"]]
    if design["pending"] or design["pages"]:
        lines.append(f"Check: oqa bd status --ws {ws}  |  oqa bd search WORDS --ws {ws}  |  oqa bd show PAGE --ws {ws}")
    return lines


def run_read(args):
    book = reader.read(args.file)
    folder = store.create(args.ws, Path(args.file), book)
    analysis_id = folder.name
    # Dashboard uploads have unique paths. A second workbook in the same workspace must not receive this progress.
    from ...dashboard import inbox
    for request in inbox.all_requests(200):
        params = request["params"]
        if (request["type"] == "analyze" and request["status"] == "running" and params.get("workspace") == args.ws
                and params.get("file") and Path(params["file"]).resolve() == Path(args.file).resolve()):
            params["analysis"] = analysis_id
            inbox.save(request)
            break
    header = [f"analysis id: {analysis_id}", f"cells: {folder / 'cells.json'}",
              f"write your analysis with format \"oqa.analysis/1\", id \"{analysis_id}\", workspace \"{args.ws}\", "
              f"source {{\"file\": \"{book['file']}\", \"sha256\": \"{book['sha256']}\"}}",
              f"publish completed cases: oqa analyze progress FILE --ws {args.ws} --total N, then: oqa analyze submit FILE --ws {args.ws}", ""]
    design = bd_context.context(args.ws)
    emit(args, {"id": analysis_id, "folder": str(folder), "book": book, "bd": design},
         header + reader.render(book) + [""] + context_lines(args.ws, design))


def run_submit(args):
    raw = sys.stdin.read() if args.file == "-" else Path(args.file).read_text(encoding="utf-8-sig")
    try:
        data = json.loads(raw)
    except ValueError as error:
        raise OqaError(f"The analysis is not valid JSON: {error}") from error
    analysis_id = data.get("id") if isinstance(data, dict) else None
    if not isinstance(analysis_id, str):
        raise OqaError("The analysis needs an id: the one printed by oqa analyze read.")
    folder = store.existing(args.ws, analysis_id)
    try:
        analysis = validate(data, home.read_json(folder / "cells.json"), args.ws, analysis_id)
        bd_context.bind(args.ws, analysis)
    except ValueError as error:
        raise OqaError(f"Analysis rejected. Fix and submit again:\n{error}") from error
    progress = folder / "progress.json"
    final = folder / "analysis.json"
    previous = {} if final.exists() else home.read_json(progress, {})
    ids = {case.id for case in analysis.cases}
    missing = {case["id"] for case in previous.get("analysis", {}).get("cases", [])} - ids
    if missing:
        raise OqaError("Include all previously published cases: " + ", ".join(sorted(missing)))
    if args.action == "progress":
        if final.exists():
            raise OqaError("Already submitted. Use analyze submit to revise a final analysis.")
        if args.total < len(ids) or args.total < 1:
            raise OqaError("--total must be positive and cover all published cases.")
        home.write_json(progress, {"analysis": analysis.model_dump(mode="json"), "total": args.total})
        return emit(args, {"id": analysis_id, "completed": len(ids), "total": args.total},
                    [f"Analysis {analysis_id}: {len(ids)}/{args.total} cases."])
    if previous and len(ids) != previous["total"]:
        raise OqaError(f"Expected {previous['total']} cases, got {len(ids)}. Publish progress again if the total changed.")
    stored = analysis.model_dump(mode="json")
    scripts = check_scripts(args.ws, stored)
    home.write_json(final, stored)
    progress.unlink(missing_ok=True)
    counts = {v: sum(c.verdict == v for c in analysis.cases) for v in ("ready", "needs_info", "skip")}
    emit(args, {"id": analysis_id, "counts": counts, "scripts": scripts},
         [f"Analysis {analysis_id} stored: {len(analysis.cases)} cases ({counts['ready']} ready, {counts['needs_info']} need info, {counts['skip']} skipped).",
          f"Scripts: {scripts['written']} of {counts['ready']} ready cases." + (f" Without one, the AI drives from the start: {', '.join(scripts['missing'])}." if scripts["missing"] else "")])


def check_scripts(ws, analysis):
    """The scripts written with the analysis must be valid. A ready case may still have none: the AI then drives it."""
    wrong, written, missing = [], 0, []
    for case in analysis["cases"]:
        if case["verdict"] != "ready":
            continue
        recipe, found = prepare.written(ws, analysis, case)
        wrong += [f"recipes/{case['id']}.json: {problem}" for problem in found]
        written += bool(recipe) and not found
        if not recipe and not found:
            missing.append(case["id"])
    if wrong:
        raise OqaError("Analysis rejected. Fix these scripts and submit again:\n" + "\n".join(wrong))
    return {"written": written, "missing": missing}


def run_show(args):
    data = store.load(args.ws, args.id)
    lines = [f"analysis {data['id']} of {data['source']['file']}"]
    for case in data["cases"]:
        lines.append(f"{case['id']}  [{case['verdict']}]  {case['title']}  ({len(case['steps'])} steps, {len(case['questions'])} questions)")
        if case.get("bd_note"):
            lines.append(f"    BD: {case['bd_note']}")
        for ref in case.get("bd_refs", []):
            lines.append(f"    BD {ref['source']} / {ref['ref']}  {ref['quote']}")
            if ref["conflict"]:
                lines.append(f"    Conflict: {ref['conflict']}  {ref['resolution']}")
        lines += [f"    ? {q['text']}" for q in case["questions"]]
    emit(args, data, lines)


def run_answers(args):
    rows, left_out = store.answers(args.ws, args.id), store.skipped(args.ws, args.id)
    lines = [f"{len(rows)} answer(s) and {len(left_out)} skipped case(s) for {args.id}"]
    lines += [f"skip  {case}" for case in left_out] + [f"{a['case']} {a.get('ref', '')}  {a['question']}\n    -> {a['answer']}" for a in rows]
    emit(args, {"answers": rows, "skipped": left_out}, lines)
