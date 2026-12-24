"""Where the values of the test data come from. The writer of a script names a source for every field, so a value that was made up is seen by
the user, and one that was chosen to fit the expected result cannot pass as given by the testcase.

`from` of `data`: {source: [fields]}. A source is a cell of the workbook (`TC!C12`, `Data!B7:I16`), `BD ...` for the Basic Design, or
`assumed: <why>`.
"""
import time

from . import data as plan

ASSUMED = "assumed:"
BD = "BD "
SHORTEST = 10


def _written(data, free, prefix):
    """{field: models} of every value the script writes out itself: not a label, not a link to another record, not a borrowed value."""
    found = {}
    for part in ("change", "records", "fill"):
        for number, spec in enumerate(data.get(part, [])):
            labels = free[number] if part == "records" else ()
            for row in [spec.get("values", {}), *spec.get("each", [])]:
                for name, value in row.items():
                    named = isinstance(value, str) and bool(prefix) and value.startswith(prefix)
                    if not named and name not in labels and not isinstance(value, dict) and name not in data.get("may_differ", []):
                        found.setdefault(name, set()).add(spec["model"])
    return found


def _asked(domain):
    return {term[0].split(".")[0] for term in domain if isinstance(term, list)}


def _range_problems(data):
    """A range that must hold only the records of the case, and what the records say about it."""
    for spec in data.get("none", []):
        asked = _asked(spec["domain"])
        if missing := sorted(set(spec.get("hide", {})) - asked - {"active"}):
            yield f"data.none {spec['model']}: hide changes {', '.join(missing)}, but the domain does not ask for it, so hidden records would still count"
        for made in (r for r in data.get("records", []) if r["model"] == spec["model"]):
            rows = [{**made.get("values", {}), **row} for row in made.get("each") or [{}]]
            if left := sorted(name for name in asked - {"id", "active"} if any(name not in row for row in rows)):
                yield f"data.records {made['id']}: the screen counts by {', '.join(left)}, so every record has to say it (also when it is empty: false)"


def problems(recipe, text_of, prefix) -> list[str]:
    """What is wrong with the sources of the test data. `text_of(ref)` is the text of cells of the workbook, None when there are no such cells."""
    data = recipe.get("data")
    if not data:
        return []
    written, sources, found = _written(data, plan.labels(recipe, prefix), prefix), data.get("from", {}), list(_range_problems(data))
    named = {name for fields in sources.values() for name in fields}
    if missing := sorted(set(written) - named):
        found.append(f"data.from names no source for {', '.join(missing)}. Write the cell of the testcase, \"BD ...\", or \"assumed: <why>\"")
    if unknown := sorted(named - set(written)):
        found.append(f"data.from names {', '.join(unknown)}, which data does not write")
    for source in sources:
        if source.startswith(ASSUMED):
            if len(source[len(ASSUMED):].strip()) < SHORTEST:
                found.append(f"data.from {source!r}: say why this value and no other")
        elif not source.startswith(BD) and not text_of(source):
            found.append(f"data.from {source!r}: no text in these cells. Write Sheet!C12 or Sheet!B7:I16")
    return found


def assumed(data) -> dict[str, str]:
    """{field: why} of the values nobody gave."""
    return {name: source[len(ASSUMED):].strip() for source, fields in (data or {}).get("from", {}).items() if source.startswith(ASSUMED) for name in fields}


def remember(approval, case_id, recipe, failed) -> bool:
    """Note the data a case is approved with. True when it is other data than before, after the case had failed: whoever reads the result
    has to know."""
    key, before = plan.key(recipe.get("data") or {}), approval.setdefault("data", {}).get(case_id)
    approval["data"][case_id] = key
    if not failed or before in (None, key):
        return False
    approval.setdefault("data_changed", {})[case_id] = time.strftime("%Y-%m-%d %H:%M:%S")
    return True
