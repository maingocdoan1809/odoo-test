"""Whether the test data is what the script asked for: compared field by field with what Odoo has, right after loading and again after the case.

Python code behind `create`, an automation or a cron may store something else than it was given. A result on such data proves nothing.
"""
import json
import math
import re

from .values import plain

AT_ONCE = 500
NOT_COMPARED = ("binary", "json", "properties", "properties_definition")
EVERY = {"active_test": False}


def same(kind, asked, stored) -> bool:
    if kind in NOT_COMPARED:
        return True
    if not asked and not stored:                                         # nothing: None, False, "" and 0 are stored alike
        return True
    if kind in ("integer", "float", "monetary"):
        try:
            return math.isclose(float(asked or 0), float(stored or 0), rel_tol=1e-9, abs_tol=1e-9)
        except (TypeError, ValueError):
            return False
    if kind == "boolean":
        return bool(asked) == bool(stored)
    if kind in ("many2many", "one2many"):
        return set(asked or []) == set(stored or [])
    if kind == "html":                                                   # Odoo wraps the text in a paragraph
        asked, stored = (re.sub(r"<[^>]*>", "", str(text or "")) for text in (asked, stored))
    if kind == "datetime":
        asked = str(asked)[:19]
    return str(asked).strip() == str(stored).strip()


def _read(client, model, ids, names):
    context = {**client.user_context, **EVERY}
    for start in range(0, len(ids), AT_ONCE):
        chunk = ids[start:start + AT_ONCE]
        there = client.call(model, "search", [[["id", "in", chunk]]], {"context": context})
        yield from client.call(model, "read", [there, names], {"load": None, "context": context})


def _change(model, record, field, asked, stored, by):
    return {"model": model, "id": record, "field": field, "asked": asked, "stored": stored, "by": by}


def records(setup, asked) -> list[dict]:
    """Every field of `asked`, {model: {id: values}}, that Odoo has another value for. `by` is the user who wrote the record last."""
    found = []
    for model, wanted in asked.items():
        fields = setup.fields(model)
        writer = ["write_uid"] if "write_uid" in fields else []
        names = sorted({name for values in wanted.values() for name in values})
        rows = {row["id"]: row for row in _read(setup, model, list(wanted), names + writer)}
        for record, values in wanted.items():
            row = rows.get(record)
            if row is None:
                found.append(_change(model, record, "", "", "deleted", None))
                continue
            found += [_change(model, record, name, value, row[name], row.get("write_uid")) for name, value in values.items() if not same(fields[name]["type"], value, row[name])]
    return found


def borrowed(viewer, picks) -> list[dict]:
    """Existing records the case uses that no longer are what it looked for. `picks`: (model, domain, field, value)."""
    found, groups = [], {}
    for model, domain, field, value in picks:
        groups.setdefault((model, json.dumps(domain), field), []).append(value)
    for (model, domain, field), values in groups.items():
        domain = json.loads(domain)
        context = {**viewer.user_context, "active_test": not any(t[0] == "active" for t in domain if isinstance(t, list))}
        still = set()
        for start in range(0, len(values), AT_ONCE):
            rows = viewer.call(model, "search_read", [[*domain, [field, "in", values[start:start + AT_ONCE]]], [field]], {"context": context})
            still |= {plain(row[field]) for row in rows}
        found += [_change(model, value, field, f"matches {domain}", "no longer", None) for value in values if value not in still]
    return found


def intruders(setup, empty, asked) -> list[dict]:
    """Records that came into a range that had to be empty, other than those of the case."""
    found = []
    for spec in empty:
        ours = asked.get(spec["model"], {})
        writer = ["write_uid"] if "write_uid" in setup.fields(spec["model"]) else []
        there = setup.call(spec["model"], "search", [spec["domain"]], {"context": setup.user_context})
        new = [record for record in there if record not in ours]
        found += [_change(spec["model"], row["id"], "", "no other record", "new", row.get("write_uid")) for row in _read(setup, spec["model"], new, writer or ["id"])]
    return found


def text(change) -> str:
    where = f"{change['model']} {change['id']}" + (f" {change['field']}" if change["field"] else "")
    return f"{where}: {change['asked']!r} -> {change['stored']!r}" if change["asked"] != "" else f"{where}: {change['stored']}"
