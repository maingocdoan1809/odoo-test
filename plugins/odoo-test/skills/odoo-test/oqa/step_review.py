"""Trace planned checks to the workbook and count live evidence independently."""
from collections import Counter
import time

from .state import GateError


def expectations(source):
    return [line.strip() for line in (source.get("expected") or "").splitlines() if line.strip()]


def validate(plan, item, source):
    rows = plan.get("step_reviews")
    if not isinstance(rows, list) or len(rows) != len(item["steps"]):
        raise GateError("Supply one step_reviews entry per approved step, in order.")
    covered = {"source_steps": set(), "source_checks": set()}
    limits = {"source_steps": len(source["steps"]), "source_checks": len(expectations(source))}
    roles = set()
    for n, row in enumerate(rows, 1):
        if not isinstance(row, dict) or type(row.get("n")) is not int or row["n"] != n:
            raise GateError(f"step_reviews needs step {n} in order.")
        for field in ("target", "action", "data", "profile", "evidence", "completion", "operation"):
            if not isinstance(row.get(field), str) or not row[field].strip():
                raise GateError(f"Step {n} needs {field}.")
        roles.add(row["profile"])
        checks = row.get("checks")
        if not isinstance(checks, list) or not checks or not all(isinstance(v, str) and v.strip() for v in checks):
            raise GateError(f"Step {n} needs a concrete check for each expected outcome.")
        for field, limit in limits.items():
            refs = row.get(field)
            if not isinstance(refs, list) or any(type(i) is not int or not 1 <= i <= limit for i in refs):
                raise GateError(f"Step {n} {field} must reference numbered workbook lines within 1..{limit}.")
            if len(set(refs)) != len(refs):
                raise GateError(f"Step {n} repeats a {field} reference.")
            covered[field].update(refs)
        if len(checks) < len(row["source_checks"]):
            raise GateError(f"Step {n} needs a check for each linked expectation line.")
        if "gap" in row and (not isinstance(row["gap"], str) or not row["gap"].strip()):
            raise GateError(f"Step {n} needs a reason for its gap.")
    if "operations" in plan and any("gap" in row for row in rows):
        raise GateError("Use a browser plan to inspect or diagnose a step with a gap.")
    for field, limit in limits.items():
        missing = sorted(set(range(1, limit + 1)) - covered[field])
        if missing:
            raise GateError(f"Workbook {field} missing from the plan: {missing}.")
    if len(roles) > 1 or "coordination" in plan:
        coord = plan.get("coordination")
        if not isinstance(coord, dict) or not all(isinstance(coord.get(k), str) and coord[k].strip()
                                                  for k in ("sessions", "shared_record", "barrier")):
            raise GateError("Multi-user plans need coordination.sessions, shared_record and barrier.")
        if "operations" in plan:
            raise GateError("Use a browser plan for multiple user sessions.")


def coverage(session, records=None):
    from . import live, operation_plans, view
    from .store import read_json

    items = {i["id"]: i for i in read_json(session.dir / "analysis.json", {}).get("cases", [])}
    plans = operation_plans.current(session, items)
    rows, priorities = [], Counter()
    if records is None:
        records = view.case_records(session)
    for case in records:
        ident = case["id"]
        plan = plans.get(ident, {})
        reviewed = {r["n"]: r for r in plan.get("step_reviews", [])}
        replayed = set()
        script = live.script_file(session, ident)
        replay = case.get("replay") or {}
        if (replay.get("status") == "PASS" and time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(case.get("script_at", 0))) <= replay.get("at", "")
                and script.is_file() and case["planned"]):
            blocks, problems = live.parse_script(script.read_text(encoding="utf-8"), case["planned"])
            if not problems:
                replayed = {b["n"] for b in blocks if b["code"] and b["shows"] and b["frame"]}
        last = case["attempts"][-1] if case["attempts"] else {}
        observed = {s["n"]: s for s in last.get("steps", [])}
        steps = case["planned"] or [{"n": n, "caption": label} for n, label in enumerate(case["source"]["steps"], 1)]
        for step in steps or [{"n": None, "caption": case["title"]}]:
            n = step["n"]
            review = reviewed.get(n, {})
            event = observed.get(n, {})
            picture = next((i["annotated"] for i in event.get("images", []) if i.get("annotated")
                            and (session.dir / i["annotated"]).is_file()), "")
            ran = event.get("status") in ("PASS", "FAIL") and bool(event.get("actual") and picture)
            method = n in replayed or (bool(review) and not review.get("gap"))
            reasons = []
            if not method:
                reasons.append(review.get("gap") or "Missing per-step operation and checks")
                if review.get("operation"):
                    priorities[review["operation"]] += 1
            if not ran:
                reasons.append(case["reason"] or last.get("reason") or
                               ("Missing step evidence" if event.get("status") in ("PASS", "FAIL") else "No observed step result"))
            rows.append({"case": ident, "sheet": case["source"]["sheet"], "row": case["row"], "step": n,
                         "action": step["caption"], "method": method, "observed": ran, "picture": picture,
                         "source_steps": review.get("source_steps", []), "source_checks": review.get("source_checks", []),
                         "operation": review.get("operation", ""), "reason": " / ".join(reasons)})
    return {"steps": sum(r["step"] is not None for r in rows), "methods": sum(r["method"] for r in rows),
            "observed": sum(r["observed"] for r in rows), "rows": rows, "priorities": dict(priorities.most_common())}
