"""The workspace's map of Odoo: menus and window actions with their XML IDs (built once per workspace and profile, cached),
plus parsed screens cached on first use. Only the slices a case needs go into its context."""
import time

from .. import paths
from . import meta


def _file(ws, profile):
    return paths.ws_dir(ws) / f"sitemap.{profile}.json"


def build(odoo, ws, profile):
    xmlids = {}
    for row in odoo.search_read("ir.model.data", ["|", ["model", "=", "ir.ui.menu"], ["model", "=", "ir.actions.act_window"]],
                                ["module", "name", "model", "res_id"], limit=20000):
        xmlids[(row["model"], row["res_id"])] = f"{row['module']}.{row['name']}"
    menus = odoo.search_read("ir.ui.menu", [], ["name", "parent_id", "action", "complete_name"], limit=5000)
    actions = odoo.search_read("ir.actions.act_window", [], ["name", "res_model", "view_mode"], limit=5000)
    out_actions = []
    menu_of = {}
    for m in menus:
        act = m.get("action") or ""
        if isinstance(act, str) and act.startswith("ir.actions.act_window,"):
            menu_of.setdefault(int(act.split(",")[1]), m.get("complete_name") or m["name"])
    for a in actions:
        x = xmlids.get(("ir.actions.act_window", a["id"]))
        if not x:
            continue
        out_actions.append({"xmlid": x, "name": a["name"], "model": a["res_model"], "menu": menu_of.get(a["id"], ""), "view_mode": a.get("view_mode", "")})
    data = {"built": time.strftime("%Y-%m-%d %H:%M"), "version": odoo.server_version(), "profile": profile,
            "actions": sorted(out_actions, key=lambda a: (not a["menu"], a["menu"], a["name"])), "screens": {}}
    paths.write_json(_file(ws, profile), data)
    return data


def load(ws, profile):
    return paths.read_json(_file(ws, profile))


def screen(odoo, ws, profile, xmlid):
    data = load(ws, profile) or {"actions": [], "screens": {}}
    if xmlid not in data.get("screens", {}):
        data.setdefault("screens", {})[xmlid] = meta.screen(odoo, xmlid)
        paths.write_json(_file(ws, profile), data)
    return data["screens"][xmlid]


def find(data, text, limit=20):
    words = [w for w in text.lower().split() if w]
    hits = [a for a in data.get("actions", []) if all(w in f"{a['xmlid']} {a['name']} {a['model']} {a['menu']}".lower() for w in words)]
    return hits[:limit]


def action_list(data, limit=400):
    """One line per menu-reachable action, for the analysis prompt."""
    rows = [a for a in data.get("actions", []) if a["menu"]][:limit]
    return "\n".join(f"{a['xmlid']} | {a['menu']} | {a['model']}" for a in rows)
