"""The workspace's map of Odoo: window actions with their XML IDs, menu path and model. Read-only, built per environment and profile."""
import time

from .. import home
from . import meta


def file(ws, env, profile):
    return home.workspace_dir(ws) / f"sitemap.{env}.{profile}.json"


def build(odoo, ws, env, profile):
    """Read menus and the window actions behind them, as the profile sees them."""
    menus = odoo.call("ir.ui.menu", "search_read", [[["action", "!=", False]]], {"fields": ["complete_name", "action"]})
    ids = sorted({int(m["action"].split(",")[1]) for m in menus if str(m["action"]).startswith("ir.actions.act_window,")})
    actions = {a["id"]: a for a in odoo.call("ir.actions.act_window", "read", [ids], {"fields": ["name", "res_model", "view_mode"]})} if ids else {}
    names = {r["res_id"]: f"{r['module']}.{r['name']}" for r in odoo.call(
        "ir.model.data", "search_read", [[["model", "=", "ir.actions.act_window"], ["res_id", "in", ids]]],
        {"fields": ["module", "name", "res_id"]})}
    rows = []
    for menu in menus:
        kind, _, action_id = str(menu["action"]).partition(",")
        action = actions.get(int(action_id)) if kind == "ir.actions.act_window" else None
        if action:
            rows.append({"xmlid": names.get(action["id"], ""), "name": action["name"], "model": action["res_model"],
                         "menu": menu["complete_name"], "view_mode": action["view_mode"]})
    rows.sort(key=lambda r: (r["menu"], r["name"]))
    data = {"built": time.strftime("%Y-%m-%d %H:%M"), "version": odoo.major, "env": env, "profile": profile, "actions": rows}
    home.write_json(file(ws, env, profile), data)
    return data



SCREEN_SCHEMA = 10


def load(ws, env, profile):
    return home.read_json(file(ws, env, profile))


def find(data, text, limit=20):
    """Actions whose XML ID, name, model or menu path contain every word of `text`."""
    words = text.lower().split()
    hits = [a for a in data.get("actions", []) if all(w in f"{a['xmlid']} {a['name']} {a['model']} {a['menu']}".lower() for w in words)]
    return hits[:limit]


def screen(odoo, ws, profile, xmlid, env="main"):
    """The parsed views of an action (fields, buttons, modifiers), cached in the sitemap file of the profile."""
    data = load(ws, env, profile) or {"actions": [], "screens": {}}
    lang = (getattr(odoo, "user_context", None) or {}).get("lang") or ""
    cached = data.get("screens", {}).get(xmlid, {})
    if cached.get("schema") == SCREEN_SCHEMA and (not lang or cached.get("lang") == lang):
        return cached
    detail = {**meta.screen(odoo, xmlid), "schema": SCREEN_SCHEMA, "lang": lang}
    if not detail.get("view_error"):
        data.setdefault("screens", {})[xmlid] = detail
        home.write_json(file(ws, env, profile), data)
    return detail
