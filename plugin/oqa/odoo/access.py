"""Why a field is absent from the screen a profile sees (Odoo's Form test: "was not found in the view").

get_views returns the arch already filtered by the profile's groups, so a field can be missing because
- the model has no such field: the script is wrong (SCRIPT), or
- a view element or the field itself carries `groups=` the profile lacks: a module, feature setting, or group may be missing (ENV), or
- the field exists but this view never shows it: the script uses the wrong screen (SCRIPT).
"""
import difflib
from html import escape
import xml.etree.ElementTree as ET

from .rpc import RpcError

VIEW_TYPES = ["form", "list", "tree", "kanban"]
# The standard full Accounting addon extends the Invoicing administrator's group hierarchy.
ACCOUNTING_FEATURE_GROUPS = {"account.group_account_readonly", "account.group_account_user"}


def _groups_on(arch, field, *, tag="field", attribute="name"):
    """Positive group XML IDs on a view element and its enclosing elements."""
    try:
        root = ET.fromstring(arch)
    except ET.ParseError:
        try:
            root = ET.fromstring(f"<oqa>{arch}</oqa>")
        except ET.ParseError:
            return set()
    found = set()
    ungated = False

    def walk(el, inherited):
        nonlocal ungated
        own = inherited | {g.strip() for g in (el.get("groups") or "").split(",") if g.strip() and not g.strip().startswith("!")}
        if el.tag == tag and el.get(attribute) == field:
            found.update(own)
            ungated |= not own
        for child in el:
            walk(child, own)

    walk(root, set())
    return None if tag == "page" and ungated else found


def _view_groups(rpc, models, target, *, tag="field", attribute="name"):
    try:
        views = rpc.search_read("ir.ui.view", [["model", "in", models], ["type", "in", VIEW_TYPES],
                                               ["arch_db", "ilike", f'{attribute}="{escape(target)}"']],
                                ["arch_db"], limit=40)
    except RpcError:
        return set()
    groups = set()
    for view in views if isinstance(views, list) else ():
        if isinstance(view, dict) and isinstance(view.get("arch_db"), str):
            found = _groups_on(view["arch_db"], target, tag=tag, attribute=attribute)
            if found is None:
                return set()
            groups |= found
    return groups


def _group_info(rpc, xmlid):
    module, _, name = xmlid.partition(".")
    try:
        rows = rpc.search_read("ir.model.data", [["module", "=", module], ["name", "=", name], ["model", "=", "res.groups"]],
                               ["res_id"], limit=1)
        if rows:
            groups = rpc.call("res.groups", "read", [[rows[0]["res_id"]]], {"fields": ["display_name"]})
            if groups:
                return groups[0].get("display_name") or xmlid, rows[0]["res_id"]
    except RpcError:
        pass
    return xmlid, None


def _group_access(rpc, group_id):
    """Check the effective groups, including the roles implied by the user's assigned groups."""
    uid = getattr(rpc, "uid", None)
    if not uid or group_id is None:
        return None
    try:
        user_fields = rpc.fields("res.users")
        field = next((name for name in ("all_group_ids", "groups_id") if name in user_fields), None)
        if field:
            rows = rpc.call("res.users", "read", [[uid]], {"fields": [field]})
            if rows and isinstance(rows[0].get(field), list):
                return group_id in rows[0][field]
    except RpcError:
        pass
    return None


def _accounting_module_gap(rpc, group, has_group):
    if group not in ACCOUNTING_FEATURE_GROUPS or has_group is not False:
        return {}
    try:
        rows = rpc.search_read("ir.module.module", [("name", "=", "accountant")], ["state"], limit=1)
    except RpcError:
        return {}
    if not isinstance(rows, list):
        return {}
    state = rows[0].get("state") if rows else "not_available"
    if state in {"uninstalled", "uninstallable", "not_available"}:
        return {"kind": "module", "module": "accountant", "module_state": state}
    return {}


def _setting_label(rpc, xmlid):
    """Odoo names the Settings checkbox that implies a group after the group: group_discount_per_so_line."""
    try:
        info = rpc.fields("res.config.settings").get(xmlid.partition(".")[2])
    except RpcError:
        return ""
    return (info or {}).get("string", "")


def page_gap(rpc, model, *, name=None, label=None):
    """Identify a missing notebook page backed by a group the profile demonstrably lacks."""
    if not model or not (name or label) or not callable(getattr(rpc, "search_read", None)):
        return None
    target, attribute = (name, "name") if name else (label, "string")
    groups = _view_groups(rpc, [model], target, tag="page", attribute=attribute)
    for group in sorted(groups):
        _, group_id = _group_info(rpc, group)
        if _group_access(rpc, group_id) is not False:
            return None
    if len(groups) > 1:
        return {"kind": "env", "message": f"Notebook tab {target!r} is unavailable. "
                f"This profile lacks the view groups: {', '.join(sorted(groups))}.",
                "dependency": {"kind": "group", "groups": sorted(groups), "page": target}}
    if groups:
        group = next(iter(groups))
        setting = _setting_label(rpc, group)
        dependency = {"kind": "setting", "setting": setting} if setting else {"kind": "group"}
        return {"kind": "env", "message": f"Notebook tab {target!r} is unavailable. "
                + (f"Enable the Odoo Settings option {setting!r} ({group})." if setting else f"This profile lacks {group}."),
                "dependency": {**dependency, "group": group, "page": target}}
    return None


def rendered_columns(item):
    """Columns the desktop client edits for an x2many: its list and the form a row opens in (Odoo's Form picks the
    editable list, else the form); the kanban subview is only used when there is no list. None when no subview is known."""
    subviews = (item or {}).get("subviews") or {}
    kinds = [k for k in ("list", "form") if k in subviews] if "list" in subviews else [k for k in ("kanban", "form") if k in subviews]
    return {c["name"] for kind in kinds for c in subviews[kind]["fields"]} or None


def similar(rpc, model, field, limit=5):
    """Field names of `model` close to `field` (by name or label), for a script repair."""
    try:
        fields = rpc.fields(model)
    except RpcError:
        return []
    tokens = [t for t in field.casefold().split("_") if len(t) >= 3 and t not in {"ids"}]

    def abbreviates(token, word):            # "qty" in "quantity", "uom" in "uom_id"
        letters = iter(word)
        return all(ch in letters for ch in token)

    def score(name):
        words = name.casefold().split("_") + str(fields[name].get("string", "")).casefold().split()
        exact = sum(t in words for t in tokens)
        short = sum(t not in words and any(abbreviates(t, w) for w in words) for t in tokens)
        return difflib.SequenceMatcher(None, field, name).ratio() + 0.3 * exact + 0.6 * short

    ranked = sorted((n for n in fields if n != field), key=score, reverse=True)
    return [f"{name} ({fields[name].get('string', '')})" for name in ranked[:limit] if score(name) >= 0.5]


def field_gap(rpc, model, field, *, view_models=()):
    """{"kind": "env"|"script", "message": ..., "group", "setting"} or None when the reason cannot be told."""
    try:
        fields = rpc.fields(model) if isinstance(model, str) and isinstance(field, str) else None
    except RpcError:
        return None
    if not isinstance(fields, dict) or not fields:
        return None
    if field not in fields:
        try:
            rows = rpc.search_read("ir.model.fields", [["model", "=", model], ["name", "=", field]], ["groups"], limit=1)
        except RpcError:
            rows = []
        if isinstance(rows, list) and rows and rows[0].get("groups"):
            labels = []
            for gid in rows[0]["groups"]:
                try:
                    labels += [g["display_name"] for g in rpc.call("res.groups", "read", [[gid]], {"fields": ["display_name"]})]
                except RpcError:
                    pass
            group_label = ", ".join(labels)
            return {"kind": "env", "group": group_label, "setting": "",
                    "dependency": {"kind": "group", "group": group_label, "field": f"{model}.{field}"},
                    "message": f"{model}.{field} is reserved to group {group_label or '?'}, which this profile lacks. "
                               "Grant the group or run the case with another profile."}
        close = similar(rpc, model, field)
        return {"kind": "script", "message": f"{model} has no field {field!r}." + (f" Close fields: {', '.join(close)}." if close else "")}
    models = sorted({model, *view_models} - {None, ""})
    for group in sorted(_view_groups(rpc, models, field)):
        label, group_id = _group_info(rpc, group)
        has_group = _group_access(rpc, group_id)
        if has_group is True:
            # A group already held by the user cannot explain the field being absent from this view.
            continue
        setting = _setting_label(rpc, group)
        target = f"{model}.{field} ({fields[field].get('string', field)})"
        dependency = _accounting_module_gap(rpc, group, has_group)
        if dependency:
            message = (f"{target} is unavailable in the current view. The standard full Accounting addon "
                       f"'accountant' is not installed (state: {dependency['module_state']}); the effective profile "
                       f"also lacks {label!r} ({group}), which exposes this control.")
        elif setting:
            dependency = {"kind": "setting", "setting": setting}
            message = f"{target} is unavailable in the current view. Check the Odoo Settings option {setting!r}, which controls {group}."
        else:
            dependency = {"kind": "group"}
            message = f"{target} is unavailable in the current view. Its Odoo group is {label!r} ({group})."
            if has_group is False:
                message += " This profile does not have that group."
        return {"kind": "env", "group": group, "setting": setting, "message": message,
                "dependency": {**dependency, "group": group, "field": f"{model}.{field}"}}
    return None
