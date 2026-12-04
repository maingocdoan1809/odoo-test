"""Profile-scoped inventory of Odoo menus, window actions, and view definitions."""
import re
from collections import defaultdict

from .rpc import RpcError

CATALOG_SCHEMA = 1
MODELS = ("ir.ui.menu", "ir.actions.act_window", "ir.ui.view")


def _read(odoo, model, fields, domain=()):
    """Read inactive records too, in stable ID order."""
    out, last_id = [], 0
    while True:
        rows = odoo.call(model, "search_read", [[*domain, ["id", ">", last_id]]], {
            "fields": fields, "limit": 1000, "order": "id",
            "context": {**odoo.user_context, "active_test": False},
        })
        out.extend(rows)
        if len(rows) < 1000:
            return out
        last_id = rows[-1]["id"]


def _kind(value):
    return "list" if value == "tree" else value


def _related_id(value):
    return value[0] if isinstance(value, (tuple, list)) and value else value or None


def _visible_menus(odoo):
    payload = odoo.call("ir.ui.menu", "load_menus", [False])
    if not isinstance(payload, dict) or not isinstance(payload.get("root"), dict):
        return None
    return {value["id"] for value in payload.values() if isinstance(value, dict) and type(value.get("id")) is int}


def _menu_entry(row, menus, visible):
    if not row["active"]:
        return "inactive"
    parent, seen = _related_id(row.get("parent_id")), {row["id"]}
    while parent in menus and parent not in seen:
        ancestor = menus[parent]
        if not ancestor["active"]:
            return "inactive_parent"
        seen.add(parent)
        parent = _related_id(ancestor.get("parent_id"))
    if visible is None:
        return "unverified"
    return "visible" if row["id"] in visible else "hidden"


def _action_id(reference):
    prefix, _, number = (reference or "").partition(",")
    return int(number) if prefix == "ir.actions.act_window" and number.isdecimal() else None


def collect(odoo):
    xmlids = {}
    for row in _read(odoo, "ir.model.data", ["module", "name", "model", "res_id"], [["model", "in", list(MODELS)]]):
        xmlids.setdefault((row["model"], row["res_id"]), f"{row['module']}.{row['name']}")
    menus = _read(odoo, "ir.ui.menu", ["name", "parent_id", "action", "complete_name", "active"])
    actions = _read(odoo, "ir.actions.act_window", ["name", "res_model", "view_mode", "views", "search_view_id"])
    notes = []
    try:
        visible = _visible_menus(odoo)
    except RpcError:
        visible = None
    if visible is None:
        notes.append("Chưa xác minh được cây menu hiển thị của profile này trên Odoo.")
    try:
        views = _read(odoo, "ir.ui.view", ["name", "model", "type", "active", "inherit_id", "mode"])
    except RpcError:
        views = []
        notes.append("Profile này chưa đọc được danh mục view.")

    index = {row["id"]: row for row in menus}
    menu_entries, action_menus = [], defaultdict(list)
    for row in menus:
        action = _action_id(row.get("action"))
        entry = {"id": row["id"], "name": row["name"], "path": row["complete_name"] or row["name"],
                 "xmlid": xmlids.get(("ir.ui.menu", row["id"]), ""), "active": bool(row["active"]),
                 "entry": _menu_entry(row, index, visible), "action": row.get("action") or "",
                 "action_xmlid": xmlids.get(("ir.actions.act_window", action), "")}
        menu_entries.append(entry)
        if action is not None:
            action_menus[action].append(entry)

    action_entries = []
    for row in actions:
        links = sorted(action_menus[row["id"]], key=lambda menu: menu["path"].casefold())
        modes = [_kind(value) for value in (row["view_mode"] or "").split(",") if value]
        bindings = {_kind(mode): view_id or None for view_id, mode in (row.get("views") or []) if mode}
        for mode in modes:
            bindings.setdefault(mode, None)
        bindings["search"] = _related_id(row.get("search_view_id")) or bindings.get("search")
        paths = [menu["path"] for menu in links if menu["entry"] == "visible"]
        fallback = [menu["path"] for menu in links if menu["entry"] == "unverified"]
        action_entries.append({"id": row["id"], "xmlid": xmlids.get(("ir.actions.act_window", row["id"]), ""),
                               "name": row["name"], "model": row["res_model"], "view_mode": row["view_mode"],
                               "menu": (paths or fallback or [""])[0], "menu_paths": paths, "bindings": bindings,
                               "menu_unverified": bool(fallback)})
    view_entries = []
    for row in views:
        parent = row.get("inherit_id") or []
        view_entries.append({"id": row["id"], "xmlid": xmlids.get(("ir.ui.view", row["id"]), ""),
                             "name": row["name"], "model": row.get("model") or "", "type": _kind(row.get("type")),
                             "active": bool(row["active"]), "mode": row.get("mode") or "",
                             "parent": parent[1] if parent else ""})
        view_entries[-1]["parent_xmlid"] = xmlids.get(("ir.ui.view", _related_id(parent)), "")
    return {"schema": CATALOG_SCHEMA, "menus": menu_entries, "views": view_entries, "actions": action_entries, "notes": notes}


def view_routes(catalog, screens):
    bound, defaults = defaultdict(list), defaultdict(list)
    for action in catalog["actions"]:
        resolved = (screens.get(action["xmlid"]) or {}).get("views") or {}
        for mode, explicit in action["bindings"].items():
            view_id = explicit or (resolved.get(mode) or {}).get("id")
            if view_id:
                bound[view_id].append(action)
            else:
                defaults[action["model"], mode].append(action)
    rows = []
    for view in catalog["views"]:
        actions = list({a["id"]: a for a in bound[view["id"]]}.values())
        routes = sorted({path for action in actions for path in action["menu_paths"]})
        possible = defaults[view["model"], view["type"]]
        if not view["active"]:
            entry = "inactive"
        elif routes:
            entry = "menu"
        elif view["mode"] == "extension":
            entry = "extension"
        elif any(a["menu_paths"] or a["menu_unverified"] for a in possible) or any(a["menu_unverified"] for a in actions):
            entry = "unverified"
        else:
            entry = "no_menu"
        refs = [{"name": a["name"], "xmlid": a["xmlid"]} for a in actions]
        rows.append({**view, "entry": entry, "menu_paths": routes, "actions": refs})
    return rows


def entries(data, kind, text="", active="all", entry="all"):
    catalog = data.get("catalog") or {}
    if catalog.get("schema") != CATALOG_SCHEMA:
        return {"built": False, "items": [], "total": 0, "notes": []}
    rows = catalog["menus"] if kind == "menus" else view_routes(catalog, data.get("screens") or {})
    words = text.casefold().split()
    items = []
    for row in rows:
        if active != "all" and row["active"] != (active == "active"):
            continue
        if entry != "all" and row["entry"] != entry:
            continue
        haystack = " ".join(str(row.get(field) or "") for field in (
            "name", "xmlid", "path", "model", "type", "action_xmlid", "parent", "parent_xmlid",
        )).casefold()
        if all(word in haystack for word in words):
            items.append(row)
    return {"built": True, "items": sorted(items, key=lambda row: (row.get("path") or row["name"]).casefold()),
            "total": len(rows), "notes": catalog["notes"]}


def navigation_notes(data, models=(), screens=(), text=""):
    """Give the agent a bounded, relevant slice of the cached system inventory."""
    inventory = data.get("catalog") or {}
    if inventory.get("schema") != CATALOG_SCHEMA:
        return ""
    actions = inventory["actions"]
    names = set(filter(None, models)) | {a["model"] for a in actions if a["xmlid"] in screens}
    if not names and text:
        words = set(re.findall(r"\w{3,}", text.casefold()))
        candidates = {a["model"] for a in actions if a["model"] and any(
            token in words for token in re.findall(r"\w{3,}", (a["name"] + " " + a["model"]).casefold())
            if token not in {"action", "management", "contact", "records", "list"})}
        names = set(sorted(candidates)[:6])
    if not names:
        return ""
    relevant = sorted((a for a in actions if a["model"] in names and a["xmlid"]),
                      key=lambda a: (a["xmlid"] not in screens, not a["menu_paths"], a["xmlid"]))
    by_xmlid = {a["xmlid"]: a for a in relevant}
    lines = ["Sitemap navigation metadata for this profile. Use live UI evidence for testcase conclusions.",
             "An action without a verified menu path can have another entry point. Standalone view XML IDs are not actions."]
    for action in relevant[:10]:
        route = "; ".join(action["menu_paths"][:3]) or "no verified menu path"
        lines.append(f"- Action {action['xmlid']} ({action['model']}): {route}.")
    hidden_menus = [m for m in inventory["menus"] if m["action_xmlid"] in by_xmlid
                    and m["entry"] in {"inactive", "inactive_parent", "hidden"}]
    for menu in hidden_menus[:6]:
        lines.append(f"- Menu {menu['path']}: {menu['entry'].replace('_', ' ')}; action {menu['action_xmlid']}.")
    listed = [v for v in view_routes(inventory, data.get("screens") or {})
              if v["model"] in names and v["entry"] != "menu"]
    for view in sorted(listed, key=lambda v: (v["entry"] not in {"inactive", "no_menu"}, v["active"], v["name"]))[:10]:
        key = view["xmlid"] or view["name"]
        details = [view["entry"].replace("_", " ")]
        if view["parent"]:
            details.append(f"inherits {view['parent_xmlid'] or view['parent']}")
        if view["actions"]:
            details.append("linked actions " + ", ".join(a["xmlid"] or a["name"] for a in view["actions"][:3]))
        lines.append(f"- View {key} ({view['model']}, {view['type']}): {', '.join(details)}.")
    return "\n".join(lines) if len(lines) > 2 else ""
