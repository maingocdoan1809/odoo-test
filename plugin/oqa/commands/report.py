"""oqa report SESSION, oqa session show SESSION."""
from .. import home, session
from ..errors import OqaError
from .output import emit
from ..run import report as xlsx


def add_parser(sub):
    report = sub.add_parser("report", help="write report.xlsx from the results of a session")
    report.add_argument("session")
    report.set_defaults(run=run_report)
    group = sub.add_parser("session", help="inspect a session").add_subparsers(dest="action", required=True)
    show = group.add_parser("show", help="status of each case, steps without a picture, reasons")
    show.add_argument("session")
    show.set_defaults(run=run_show)


def run_report(args):
    folder = session.find(args.session)
    try:
        target = xlsx.write(folder)
    except FileNotFoundError as error:
        raise OqaError(str(error)) from error
    emit(args, {"report": str(target)}, [f"Report written: {target}"])


def run_show(args):
    folder, meta, analysis = session.load(args.session)
    results = {p.stem: home.read_json(p) for p in sorted((folder / "results").glob("*.json"))}
    rows, lines = [], [f"session {args.session} on {meta['workspace']}/{meta['env']}/{meta['profile']}"]
    for case in analysis["cases"]:
        done = results.get(case["id"]) or {}
        steps = done.get("steps", [])
        missing = [s["n"] for s in steps if s["status"] != "NOT_RUN" and not any((folder / p).is_file() for p in s["shots"] if p)]
        status = done.get("status") or ("not run" if case["verdict"] == "ready" else case["verdict"])
        rows.append({"case": case["id"], "status": status, "reason": done.get("reason", ""), "steps_without_picture": missing})
        lines.append(f"{case['id']:<16} {status:<10} {done.get('reason', '')}" + (f"  no picture at steps {missing}" if missing else ""))
    emit(args, rows, lines)
