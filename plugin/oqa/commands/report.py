"""oqa report SESSION, oqa session show | list | delete."""
from .. import home, session
from ..errors import OqaError
from ..dashboard import storage
from .output import emit
from ..run import report as xlsx


def add_parser(sub):
    report = sub.add_parser("report", help="write report.xlsx from the results of a session")
    report.add_argument("session")
    report.set_defaults(run=run_report)
    group = sub.add_parser("session", help="inspect sessions, see how much room they take, delete one").add_subparsers(dest="action", required=True)
    show = group.add_parser("show", help="status of each case, steps without a picture, reasons")
    show.add_argument("session")
    show.set_defaults(run=run_show)
    group.add_parser("list", help="every session with its workspace, state and size, the largest first").set_defaults(run=run_list)
    delete = group.add_parser("delete", help="remove a session with its pictures. Its analysis and the records in Odoo stay")
    delete.add_argument("session")
    delete.add_argument("--force", action="store_true", help="also when its results were not downloaded from the dashboard")
    delete.set_defaults(run=run_delete)


def megabytes(size):
    return f"{size / 1024 ** 2:.1f} MB"


def run_list(args):
    data = storage.overview()
    emit(args, data, [f"{megabytes(s['bytes']):>10}  {s['id']}  {s['workspace']}  {s['phase']}{'  downloaded' if s['exported'] else ''}  {s['source']}" for s in data["sessions"]]
         + [f"{megabytes(w['bytes']):>10}  workspace {w['name']}" for w in data["workspaces"]] + [f"{megabytes(data['bytes']):>10}  in all"])


def run_delete(args):
    done = storage.delete(args.session, args.force)
    emit(args, done, [f"{args.session} deleted, {megabytes(done['bytes'])} free again."])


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
