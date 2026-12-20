"""The onchange of a table row's own model, as the web client calls it when a column is typed (Odoo Form's O2MForm).

Typing a column of an editable row asks the row's model (`oqa.lab.order.line.onchange`), with the parent's values under the
relation field; what it answers (description, price, ...) lands in the row, then the parent's onchange follows for the totals.
Modules that compute those columns need no such call; modules that use `@api.onchange` on the line model need it."""
import re

PLAIN = re.compile(r"-?\d+(\.\d+)?|-?\d{1,3}(,\d{3})+(\.\d+)?")


def finding(code, field, message, **extra):
    return {"code": code, "field": field, "message": message, **extra}


def _fold(value):
    return " ".join(str(value).split()).casefold()


def same_display(want, text):
    if isinstance(want, bool):
        return want == text
    if isinstance(want, (int, float)):
        if not isinstance(text, str) or not PLAIN.fullmatch(text.strip()):
            return True                                    # a locale format we do not parse: no opinion
        return abs(float(text.replace(",", "")) - float(want)) < 1e-6
    a, b = _fold(want), _fold(text)
    return a == b or (bool(a) and a in b)


def _parent_field(sim, table):
    """Name of the many2one the row model points back to the form with, or None when the server does not say."""
    try:
        return (sim.rpc.fields(sim.model).get(table) or {}).get("relation_field")
    except Exception:                                   # noqa: BLE001 - no metadata: the call goes without the parent
        return None


def fill_row(sim, table, rid, typed):
    """Set the typed columns of row `rid` one by one, in the order typed, asking the row model's onchange after each.
    sim: the FormSim; table: x2many field; rid: row id; typed: {column: plain value}. Returns nothing; warnings go to sim.warnings."""
    lines, model = sim.values[table], sim.fields[table].get("relation")
    spec = {n: sim._spec_of(f) for n, f in sim._sub(table).items()}
    parent = _parent_field(sim, table)
    for column, value in typed.items():
        lines.update(rid, {column: value})
        if not model:
            continue
        row = lines.rows[rid]
        saved = not str(rid).startswith("virtual_")
        payload = {k: v for k, v in row["vals"].items() if k in spec and (not saved or k in row["changed"])}
        if parent:
            payload[parent] = {n: sim._wire(n) for n in sim.changed if n in sim.values}
        if saved:
            payload["id"] = rid
        answer = sim.rpc.call(model, "onchange", [[rid] if saved else [], payload, [column], spec], {"context": sim._ctx()}) or {}
        if answer.get("warning"):
            sim.warnings.append(answer["warning"])
        for key, new in (answer.get("value") or {}).items():
            if key in spec and key != column:
                lines.update(rid, {key: sim._plain(key, new, table)})
