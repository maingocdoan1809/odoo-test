"""oqa analyze read | submit | show."""
import json
import sys
from pathlib import Path

from .. import home, workspace
from ..testcase import store
from ..testcase.validate import validate
from ..errors import OqaError
from .output import emit
from ..testcase import reader


def add_parser(sub):
    group = sub.add_parser("analyze", help="read a testcase workbook and store its analysis").add_subparsers(dest="action", required=True)

    read = group.add_parser("read", help="print every sheet with merged cells resolved, and the workspace context")
    read.add_argument("file")
    read.add_argument("--ws", required=True)
    read.set_defaults(run=run_read)

    submit = group.add_parser("submit", help="check the analysis JSON the agent wrote and store it")
    submit.add_argument("file", help="analysis JSON, or - for stdin")
    submit.add_argument("--ws", required=True)
    submit.set_defaults(run=run_submit)

    given = group.add_parser("answers", help="the user's answers and the cases the user chose to skip (written on the dashboard)")
    given.add_argument("id")
    given.add_argument("--ws", required=True)
    given.set_defaults(run=run_answers)

    show = group.add_parser("show", help="print a stored analysis")
    show.add_argument("id")
    show.add_argument("--ws", required=True)
    show.set_defaults(run=run_show)


def context_lines(ws):
    """What the agent needs besides the cells: language, sitemap files, Basic Design folders."""
    data = workspace.load(ws)
    lines = [f"== context for workspace {ws}", f"language: {data['lang']}"]
    maps = sorted(home.workspace_dir(ws).glob("sitemap.*.json"))
    lines += [f"sitemap: {m}" for m in maps] or [f"sitemap: none yet (run: oqa workspace sitemap {ws})"]
    lines += [f"basic design: {root}" for root in data["bd_roots"]] or ["basic design: none registered"]
    return lines


def run_read(args):
    book = reader.read(args.file)
    folder = store.create(args.ws, Path(args.file), book)
    analysis_id = folder.name
    header = [f"analysis id: {analysis_id}", f"cells: {folder / 'cells.json'}",
              f"write your analysis with format \"oqa.analysis/1\", id \"{analysis_id}\", workspace \"{args.ws}\", "
              f"source {{\"file\": \"{book['file']}\", \"sha256\": \"{book['sha256']}\"}}, then: oqa analyze submit FILE --ws {args.ws}", ""]
    emit(args, {"id": analysis_id, "folder": str(folder), "book": book},
         header + reader.render(book) + [""] + context_lines(args.ws))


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
    except ValueError as error:
        raise OqaError(f"Analysis rejected. Fix and submit again:\n{error}") from error
    home.write_json(folder / "analysis.json", analysis.model_dump(mode="json"))
    counts = {v: sum(c.verdict == v for c in analysis.cases) for v in ("ready", "needs_info", "skip")}
    emit(args, {"id": analysis_id, "counts": counts},
         [f"Analysis {analysis_id} stored: {len(analysis.cases)} cases ({counts['ready']} ready, {counts['needs_info']} need info, {counts['skip']} skipped)."])


def run_show(args):
    data = store.load(args.ws, args.id)
    lines = [f"analysis {data['id']} of {data['source']['file']}"]
    for case in data["cases"]:
        lines.append(f"{case['id']}  [{case['verdict']}]  {case['title']}  ({len(case['steps'])} steps, {len(case['questions'])} questions)")
        lines += [f"    ? {q['text']}" for q in case["questions"]]
    emit(args, data, lines)


def run_answers(args):
    rows, left_out = store.answers(args.ws, args.id), store.skipped(args.ws, args.id)
    lines = [f"{len(rows)} answer(s) and {len(left_out)} skipped case(s) for {args.id}"]
    lines += [f"skip  {case}" for case in left_out] + [f"{a['case']}  {a['question']}\n    -> {a['answer']}" for a in rows]
    emit(args, {"answers": rows, "skipped": left_out}, lines)
