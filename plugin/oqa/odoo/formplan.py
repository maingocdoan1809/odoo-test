"""`oqa form plan`: a dry run of a form with Odoo's own onchange (see formsim)."""
from .formlines import LineSet
from .formsim import FormSim


def plan(rpc, model, view, steps, *, record_id=None, context=None):
    """Dry run for `oqa form plan`: open the form and apply the steps in order. A step is (field, value), ("+table", {column: value})
    to add a row, or ("~table:index", {column: value}) to edit one."""
    sim = FormSim(rpc, model, view, context=context, record_id=record_id).open()
    log = []
    for name, value in steps:
        sim.moved = set()
        if name.startswith("+"):
            found = sim.add_line(name[1:], value)
        elif name.startswith("~"):
            table, _, index = name[1:].partition(":")
            found = sim.set_line(table, int(index or 0), value)
        else:
            found = sim.set(name, value)
        own = name.lstrip("+~").partition(":")[0]
        log.append({"set": name, "value": value, "findings": found, "moved": sorted(sim.moved - {own})})
    return {"model": model, "steps": log, "required_missing": sim.missing_required(), "requirements": requirements(sim),
            "warnings": sim.warnings, "fields": sim.snapshot()}


def requirements(sim):
    """Every field the view makes required, always or under a condition, with its state after the steps applied so far.

    `always`: the view says required without a condition. `expression`: the condition otherwise. `required_now`: Odoo's answer for
    the values on the form now. `hidden_now`: a hidden field is still validated by the web client. `empty`: nothing entered yet.
    """
    rows = []
    for name, field in sim.fields.items():
        expression = field.get("required")
        if expression in (False, None, "", 0, "0"):
            continue
        value = sim.values.get(name)
        always = expression in (True, 1, "1", "True")
        rows.append({"field": name, "label": field.get("string") or field.get("label") or name, "always": always,
                     "expression": None if always else expression, "required_now": sim.state(name, "required") is True,
                     "hidden_now": sim.state(name, "invisible") is True,
                     "empty": field.get("type") != "boolean" and (value in (False, None, "") or (isinstance(value, LineSet) and not len(value)))})
    return rows
