"""oqa start NAME --analysis ID, and oqa recipe check | approve SID."""
import time

from .. import home, session
from ..errors import OqaError
from .output import emit
from ..recipe import check, origin
from ..run.session_run import has_failed


def add_parser(sub):
    start = sub.add_parser("start", help="open a test session from a stored analysis")
    start.add_argument("workspace")
    start.add_argument("--analysis", required=True)
    start.add_argument("--env", default="main")
    start.add_argument("--profile", default="admin")
    start.set_defaults(run=run_start)

    group = sub.add_parser("recipe", help="check and approve the recipes of a session").add_subparsers(dest="action", required=True)
    for name, handler in (("check", run_check), ("approve", run_approve)):
        parser = group.add_parser(name)
        parser.add_argument("session")
        parser.add_argument("--case", action="append", help="only this case (repeat for several)")
        parser.set_defaults(run=handler)
    for name in ("check", "approve"):
        group.choices[name].add_argument("--offline", action="store_true", help="skip the form simulation (it needs Odoo and takes 2-3 s per form)")


def run_start(args):
    folder = session.create(args.workspace, args.analysis, args.env, args.profile)
    analysis = home.read_json(folder / "analysis.json")
    ready = [c["id"] for c in analysis["cases"] if c["verdict"] == "ready"]
    waiting = [c["id"] for c in analysis["cases"] if c["verdict"] == "needs_info"]
    seeded = sorted(p.stem for p in (folder / "recipes").glob("*.json"))
    emit(args, {"session": folder.name, "recipes_dir": str(folder / "recipes"), "ready": ready, "needs_info": waiting, "seeded": seeded},
         [f"session: {folder.name}", f"recipes go in: {folder / 'recipes'} (one file per case, named CASE.json)",
          f"ready ({len(ready)}): {', '.join(ready) or 'none'}", f"need info, no recipe ({len(waiting)}): {', '.join(waiting) or 'none'}",
          f"opening command prepared ({len(seeded)}): {', '.join(seeded) or 'none'}. Extend these scripts or let AI continue.",
          f"then: oqa recipe check {folder.name}"])


def load_recipes(sid, only=None):
    """[(case, recipe or None, [problems])] for the ready cases of a session."""
    folder, _, analysis = session.load(sid)
    rows = []
    only = [only] if isinstance(only, str) else only
    for case in analysis["cases"]:
        if case["verdict"] != "ready" or (only and case["id"] not in only):
            continue
        recipe = home.read_json(folder / "recipes" / f"{case['id']}.json")
        rows.append((case, recipe, check.problems(recipe, case) if recipe else [f"no recipe file recipes/{case['id']}.json"]))
    missing = [c for c in (only or []) if c not in [case["id"] for case, _, _ in rows]]
    if missing:
        raise OqaError(f"Not a ready case of session {sid}: {', '.join(missing)}.")
    return rows


def simulate_all(args, rows):
    """{case id: (errors, warnings, forms)} for the cases whose static check passed, or ({}, note) when Odoo cannot be reached."""
    from .. import workspace
    from . import simulate

    wanted = [(c, r) for c, r, p in rows if r and not p]
    if args.offline or not wanted:
        return {}, "form simulation skipped (--offline)" if args.offline else ""
    _, meta, _ = session.load(args.session)
    try:
        rpc = workspace.rpc(meta["workspace"], meta["env"], meta["profile"])
    except OqaError as error:
        return {}, f"form simulation skipped: {error}"
    return {c["id"]: simulate.replay(rpc, meta["workspace"], meta["env"], meta["profile"], r["commands"]) for c, r in wanted}, ""


def run_check(args):
    rows = load_recipes(args.session, args.case)
    simulated, note = simulate_all(args, rows)
    report = []
    for case, recipe, found in rows:
        errors, warnings, forms = simulated.get(case["id"], ([], [], 0))
        problems = found + errors
        report.append({"case": case["id"], "ok": not problems, "problems": problems, "warnings": warnings, "forms_simulated": forms,
                       **(check.summary(recipe) if recipe and not found else {})})
    lines = []
    for item in report:
        lines.append(f"{'OK  ' if item['ok'] else 'FAIL'}  {item['case']}" +
                     (f"  {item['commands']} commands, {item['may_write']} may write, digest {item['digest'][:8]}" if item["ok"] else "") +
                     (f"  ({item['forms_simulated']} form(s) simulated)" if item["forms_simulated"] else "") +
                     (f"  (loads {', '.join(f'{n} {model}' for model, n in item['data'].items())})" if item.get("data") else "") +
                     ("  -> AI continues on the same screen" if item.get("handoff") else ""))
        lines += [f"        {p}" for p in item["problems"]] + [f"        warning: {w}" for w in item["warnings"]]
    lines += [note] if note else []
    emit(args, report, lines)
    return 0 if all(i["ok"] for i in report) else 2


def run_approve(args):
    rows = load_recipes(args.session, args.case)
    simulated, note = simulate_all(args, rows)
    bad = {c["id"]: p + simulated.get(c["id"], ([], [], 0))[0] for c, _, p in rows}
    bad = {case: problems for case, problems in bad.items() if problems}
    if bad:
        raise OqaError(f"Not approved. Fix these first (oqa recipe check {args.session}): " + "; ".join(f"{c}: {p[0]}" for c, p in bad.items()))
    folder = session.find(args.session)
    approval = home.read_json(folder / "approval.json", {"digests": {}})
    approval["digests"].update({c["id"]: check.digest(r) for c, r, _ in rows})
    changed = [c["id"] for c, r, _ in rows if origin.remember(approval, c["id"], r, has_failed(folder, c["id"]))]
    approval["approved_at"] = time.strftime("%Y-%m-%d %H:%M:%S")
    home.write_json(folder / "approval.json", approval)
    emit(args, approval, [f"Approved {len(rows)} case(s). Recipes are now frozen: any change needs a new approval."]
         + ([f"The test data of {', '.join(changed)} changed after the case had failed. The report says so, and the user has to be told why."] if changed else []) + ([note] if note else []))
