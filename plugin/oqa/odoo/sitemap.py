"""The workspace's map of Odoo: window actions with their XML IDs, menu path and model. Read-only, built per environment and profile."""
import time

from .. import home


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
    data = {"built": time.strftime("%Y-%m-%d %H:%M"), "version": odoo.version, "env": env, "profile": profile, "actions": rows}
    home.write_json(file(ws, env, profile), data)
    return data

