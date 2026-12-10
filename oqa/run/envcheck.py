"""Before the user confirms a plan: which cases will stop on a Settings option, group or app the profile lacks.

A case whose text names a field that this profile's view hides (invisible=1, or gated by a group) cannot pass whatever the
script does. Saying so at approval costs no browser and no agent call; finding out at run time cost 5 calls and 5 minutes.
The match is on the field's label inside the approved steps, so it names candidates for the user to read, not verdicts."""
from .. import store
from ..odoo import sitemap
from ..odoo.access import field_gap
from .preflight import HIDDEN

MIN_LABEL = 5            # shorter labels ("Date", "Name") appear in every text and say nothing
MAX_PROBES = 25          # field_gap reads views; keep a screen's cost bounded


def case_text(case):
    analysis = case.get("analysis") or {}
    parts = [(case.get("raw") or {}).get("precondition", "")]
    for step in analysis.get("steps", []):
        parts += [step.get("action", ""), step.get("expected", "")]
    return " ".join(str(p) for p in parts).casefold()


def issues(text, model, form_fields, model_fields, gap):
    """[(field, message)] for labels found in text. form_fields: {name: {invisible,...}} of the form view; model_fields: fields_get;
    gap(name): access.field_gap result or None."""
    found, probes = [], 0
    for name, info in model_fields.items():
        label = str(info.get("string") or "").split(" (")[0].strip()      # "Discount (%)" is written "discount" in a case
        if len(label) < MIN_LABEL or label.casefold() not in text:
            continue
        shown = form_fields.get(name)
        if shown is not None:
            # a one-word label on a plain field ("Payment", "Employee") is mostly a technical field a case mentions in passing
            specific = " " in label or info.get("type") in ("one2many", "many2many")
            if specific and shown.get("invisible") in HIDDEN:
                found.append((name, f"{model}.{name} ({label}) is hidden for good in this profile's form (invisible=1): a Settings option, group or app is missing."))
        elif probes < MAX_PROBES:
            probes += 1
            reason = gap(name)
            if reason and reason.get("kind") == "env":
                found.append((name, reason["message"]))
    return found


def check(sid, rpc):
    sess = store.session(sid)
    out = []
    for case in store.cases(sid):
        analysis = case.get("analysis") or {}
        text, profile = case_text(case), analysis.get("profile") or sess["data"].get("profile") or "admin"
        for xmlid in analysis.get("screens", []):
            try:
                screen = sitemap.screen(rpc, sess["ws"], profile, xmlid)
                model = screen["model"]
                form = {f["name"]: f for f in ((screen.get("views") or {}).get("form") or {}).get("fields", [])}
                hits = issues(text, model, form, rpc.fields(model), lambda n, m=model: field_gap(rpc, m, n, view_models=(m,)))
            except Exception as err:        # a screen the profile cannot read is reported, not hidden
                out.append({"case": case["id"], "screen": xmlid, "problem": f"cannot check: {type(err).__name__}: {err}"})
                continue
            out.extend({"case": case["id"], "screen": xmlid, "field": f, "problem": msg} for f, msg in hits)
    return out
