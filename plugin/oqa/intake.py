"""Check what was read from a workbook, so the coordinating session can correct it before the analysis.

The header reader is mechanical: it can leave a title empty or equal to the case number, glue two cases together when an
ID cell is empty, or skip a sheet it does not recognize. `audit` lists those doubts; the coordinator reads the cases and fixes
them with `session patch-cases`, `session import-cases` (new or replaced cases) and `session drop-cases`.
"""
import re
from collections import defaultdict
from pathlib import Path

from . import OqaError, store, workbook

TEXT_FIELDS = ("title", "precondition", "steps", "expected", "role", "data")


def _issues_of(case):
    out = []
    title = str(case.get("title") or "").strip()
    if not title:
        out.append("no title")
    elif re.fullmatch(r"[\s#No.\-_]*\d+[\s.)]*", title) or title.casefold() in (str(case["id"]).casefold(), str(case["id"]).split("!")[-1].casefold()):
        out.append(f"title {title!r} is only a number or the case id")
    if re.fullmatch(r"R\d+", str(case["id"]).split("!")[-1]):
        out.append("no ID cell in the workbook: the id was made from the row number")
    if "@" in str(case["id"]):
        out.append("the same id appears more than once")
    if not (case.get("steps") or case.get("expected")):
        out.append("no steps and no expected result")
    if len(re.findall(r"(?m)^\s*(?:1|①)[.)]", str(case.get("steps") or ""))) > 1:
        out.append("steps restart at 1 more than once: this may be several cases merged into one")
    return out


def _gaps(cases):
    """Ids such as AL01, AL02, AL04 -> AL03 is missing (only when the numbers look like one running series)."""
    series = defaultdict(list)
    for c in cases:
        m = re.fullmatch(r"(.*?)(\d+)", str(c["id"]).split("!")[-1])
        if m:
            series[(c["sheet"], m.group(1), len(m.group(2)))].append(int(m.group(2)))
    out = []
    for (sheet, prefix, width), numbers in series.items():
        numbers = sorted(set(numbers))
        if len(numbers) >= 3:
            out += [f"{sheet}: {prefix}{str(n).zfill(width)} is missing between {prefix}{str(numbers[0]).zfill(width)} and "
                    f"{prefix}{str(numbers[-1]).zfill(width)}" for n in range(numbers[0], numbers[-1]) if n not in numbers][:10]
    return out


def _unread_sheets(path, cases):
    import openpyxl
    out = []
    read = {c["sheet"] for c in cases}
    for ws in openpyxl.load_workbook(path, data_only=True).worksheets:
        filled = sum(1 for row in ws.iter_rows(values_only=True) if any(v not in (None, "") for v in row))
        if ws.title not in read and filled > 3:
            out.append(f"sheet {ws.title!r} has {filled} filled rows but no testcase table was recognized: read it with `session dump`")
    return out


def audit(sid):
    sess = store.session(sid)
    cases = [c["raw"] for c in store.cases(sid)]
    issues = {c["id"]: _issues_of(c) for c in cases}
    issues = {k: v for k, v in issues.items() if v}
    try:
        notes = _unread_sheets(sess["workbook"], cases)
    except (OSError, ImportError, KeyError, ValueError):
        notes = []
    return {"cases": len(cases), "case_issues": issues, "missing_in_series": _gaps(cases), "sheets": notes}


def listing(sid):
    """One line per case for the coordinator: id, sheet!row, title, start of the steps."""
    return [{"id": c["id"], "at": f"{c['raw'].get('sheet')}!{(c['raw'].get('rows') or [c['raw'].get('row')])[0]}",
             "title": c["raw"].get("title", ""), "steps": " / ".join(str(c["raw"].get("steps") or "").split("\n")[:2])[:140],
             "expected": str(c["raw"].get("expected") or "")[:80]} for c in store.cases(sid)]


def patch(sid, items):
    """[{id, title?, precondition?, steps?, expected?, role?, data?}]: change the text of cases already read."""
    done, unknown = [], []
    for item in items:
        current = store.case(sid, item.get("id"))
        if not current:
            unknown.append(item.get("id"))
            continue
        raw = {**current["raw"], **{k: str(v) for k, v in item.items() if k in TEXT_FIELDS}}
        store.update_case(sid, current["id"], raw=raw)
        done.append(current["id"])
    if done:
        store.event(sid, "intake_fixed", data={"cases": done})
    return {"patched": done, "unknown_ids": unknown}


def drop(sid, ids):
    known = {c["id"] for c in store.cases(sid)}
    store.delete_cases(sid, [i for i in ids if i in known])
    return {"dropped": [i for i in ids if i in known], "unknown_ids": [i for i in ids if i not in known]}
