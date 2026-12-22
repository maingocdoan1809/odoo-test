"""Replay the `set` and `save` commands of a recipe on Odoo's own form simulation, before any browser opens.

Finds, per `save`, the fields the form requires (always, or because of the values set so far) that the recipe has not filled, and values
that cannot be set: a choice that does not exist, a record that matches nothing, a date in the wrong format. Reads only (onchange).
"""
from ..odoo import formplan, sitemap
from ..recipe.ops import RUN_KEY
from ..ui.shadow import action_defaults

ERRORS = {"bad_selection", "bad_date"}                    # the value can never be set
WARNINGS = {"set_readonly", "set_hidden", "not_selectable", "not_in_view", "onchange_warning"}


def open_form(rpc, ws, env, profile, action):
    """(FormSim opened on a new record, note). The form is the action's form view for the profile."""
    shown = sitemap.screen(rpc, ws, profile, action, env=env)
    view = (shown.get("views") or {}).get("form")
    if not view:
        return None, f"{action} has no form view for this profile"
    sim = formplan.FormSim(rpc, shown["model"], view, context=action_defaults(rpc, action)).open()
    return sim, ""


def replay(rpc, ws, env, profile, commands):
    """(errors, warnings, forms) for the commands of one case. `forms` counts the new-record forms simulated."""
    errors, warnings, forms = [], [], 0
    sim, action, own = None, None, set()
    for command in commands:
        op, args, name = command["op"], command.get("args", {}), command["id"]
        if op in ("open", "menu", "back", "reload", "row.open", "switch"):
            sim, action = None, args.get("action") if op == "open" else None
        elif op == "new" and action:
            try:
                sim, note = open_form(rpc, ws, env, profile, action)
            except Exception as error:      # a form the simulation cannot open must not block the recipe
                sim, note = None, f"{type(error).__name__}: {str(error)[:120]}"
            forms += sim is not None
            own = set()
            warnings += [f"{name}: form of {action} not simulated ({note})"] if note else []
        elif op == "set" and sim:
            for field, value in args["values"].items():
                if isinstance(value, dict) or field not in sim.fields:        # a read value, or a field of another dialog
                    own.add(field)
                    continue
                kind = sim.fields[field].get("type")
                if kind == "many2one" and RUN_KEY in str(value) or kind == "many2many" and value == "":
                    own.add(field)                  # a record this recipe creates itself, or tags being cleared: nothing to look up
                    continue
                for item in sim.set(field, value):
                    (errors if item["code"] in ERRORS else warnings if item["code"] in WARNINGS else []).append(f"{name} set {field}: {item['message']}")
                if field in sim.unresolved:
                    warnings.append(f"{name} set {field}: {value!r} matches no single record (or the simulation cannot follow it)")
        elif op == "save" and sim and not args.get("expect_error"):
            errors += [f"{name} save: {m['field']} is required ({'if ' + str(m['expression']) if m.get('expression') not in (None, '1', True) else 'always'}) and not filled yet"
                       for m in sim.missing_required() if m["field"] not in own]
            sim = None
    return errors, warnings, forms
