"""What was done to the database for a case, kept in `data/<case>.json` of the session for the report and the dashboard: what the script asked
for, what Odoo stored when it was read back, and when it was taken back. Only a few records of each kind are kept as an example.
"""
import time

from .. import home
from ..recipe import data as plan
from ..recipe import origin

SAMPLE = 5
LOADED, NOT_LOADED, NOT_RECORDED = "LOADED", "NOT_LOADED", "NOT_RECORDED"


def _path(folder, case_id):
    return folder / "data" / f"{case_id}.json"


def _asked(spec):
    each = [{**spec.get("values", {}), **row} for row in spec.get("each", [])[:SAMPLE]]
    return each or [spec.get("values", {})]


def items(data, found=None) -> list[dict]:
    """One row for every entry of `data`. `found` is the answer of the shell, in the order of `data`."""
    found = found or {}
    rows = [{"kind": "none", "model": s["model"], "asked": [s["domain"]], "count": (found.get("hidden") or {}).get(s["model"], 0), "stored": []} for s in data.get("none", [])]
    for kind in ("change", "records", "fill"):
        answers = found.get(kind, [])
        for number, spec in enumerate(data.get(kind, [])):
            answer = answers[number] if number < len(answers) else {}
            count = plan.amount(spec) if kind == "records" else 1 if kind == "change" else None
            rows.append({"kind": kind, "model": spec["model"], "asked": _asked(spec), "count": answer.get("count", count), "seen": answer.get("seen"), "reused": answer.get("reused", 0), "stored": answer.get("stored", [])})
    return rows


def loaded(folder, case_id, scope, log):
    home.write_json(_path(folder, case_id), {"scope": scope, **log})


def log_of(data, found) -> dict:
    return {"status": LOADED, "reason": "", "at": time.strftime(home.STAMP), "back": "", "left": [], "items": items(data, found), "assumed": origin.assumed(data)}


def refused(folder, case_id, data, reason):
    home.write_json(_path(folder, case_id), {"scope": "", "status": NOT_LOADED, "reason": reason, "at": "", "back": "", "left": [], "items": items(data)})


def checked(folder, case_id, note, changes=()):
    """The data was compared again after the case."""
    if log := home.read_json(_path(folder, case_id)):
        home.write_json(_path(folder, case_id), {**log, "checked": {"at": time.strftime(home.STAMP), "note": note, "changes": list(changes)[:20]}})


def taken_back(folder, left, scope=None, keep=()):
    """The data of `scope` is gone, except the records in `left`. Without a scope: of everything an earlier run did not take back, except `keep`."""
    for path in sorted((folder / "data").glob("*.json")):
        log = home.read_json(path) or {}
        if log.get("status") == LOADED and not log["back"] and (log["scope"] == scope if scope else log["scope"] not in keep):
            home.write_json(path, {**log, "back": time.strftime(home.STAMP), "left": left})


def of(folder, case_id, recipe=None) -> dict | None:
    """What is known about the data of a case. None when it needs none. A run of an older version kept nothing: then only the plan is told."""
    log = home.read_json(_path(folder, case_id))
    if log:
        return {**log, "changed_after_fail": (home.read_json(folder / "approval.json", {}) or {}).get("data_changed", {}).get(case_id, "")}
    if not (recipe or {}).get("data"):
        return None
    return {"scope": "", "status": NOT_RECORDED, "reason": "", "at": "", "back": "", "left": [], "items": items(recipe["data"])}
