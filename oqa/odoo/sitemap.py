"""The workspace's map of Odoo: menus and window actions with their XML IDs (built once per workspace and profile, cached),
plus parsed screens cached on first use. Only the slices a case needs go into its context."""
import time
from threading import Lock

from .. import OqaError, paths
from . import catalog, meta
from .rpc import RpcError

SCREEN_SCHEMA = 5
_screen_cache_lock = Lock()


def _file(ws, profile):
    return paths.ws_dir(ws) / f"sitemap.{profile}.json"


def build(odoo, ws, profile):
    inventory = catalog.collect(odoo)
    actions = [{k: a[k] for k in ("xmlid", "name", "model", "menu", "view_mode", "debug_menu_paths")}
               for a in inventory["actions"] if a["xmlid"]]
    data = {"built": time.strftime("%Y-%m-%d %H:%M"), "version": odoo.server_version(), "profile": profile,
            "actions": sorted(actions, key=lambda a: (not a["menu"], a["menu"], a["name"])), "screens": {},
            "catalog": inventory}
    with _screen_cache_lock:
        paths.write_json(_file(ws, profile), data)
    return data


def load(ws, profile):
    return paths.read_json(_file(ws, profile))


def screen(odoo, ws, profile, xmlid, *, include_model_fields_on_error=False):
    data = load(ws, profile) or {"actions": [], "screens": {}}
    cached = data.get("screens", {}).get(xmlid, {})
    if cached.get("schema") == SCREEN_SCHEMA:
        return cached
    detail = {**meta.screen(odoo, xmlid, include_model_fields_on_error=include_model_fields_on_error),
              "schema": SCREEN_SCHEMA}
    if detail.get("view_error"):
        return detail
    with _screen_cache_lock:
        data = load(ws, profile) or data
        data.setdefault("screens", {})[xmlid] = detail
        paths.write_json(_file(ws, profile), data)
    return detail


def standalone_view(odoo, data, view_id):
    """Read the original architecture even for an inactive view or a view without an action."""
    from xml.etree.ElementTree import ParseError

    views = (data.get("catalog") or {}).get("views", [])
    view = next((entry for entry in views if entry["id"] == view_id), None)
    if view is None:
        raise OqaError("Không tìm thấy view trong sitemap. Cập nhật sitemap để đọc danh mục hiện tại.")
    rows = odoo.call("ir.ui.view", "read", [[view_id]], {"fields": ["arch_db"], "context": {
        **odoo.user_context, "active_test": False,
    }})
    if not rows or not rows[0].get("arch_db"):
        raise OqaError("Profile hiện tại chưa đọc được khai báo của view.")
    try:
        fields = odoo.fields(view["model"]) if view["model"] else {}
    except RpcError:
        fields = {}
    try:
        layout = meta.parse_arch(rows[0]["arch_db"], fields, view["type"])
    except ParseError as err:
        raise OqaError("Không đọc được XML gốc của view.") from err
    return {**view, "views": {view["type"]: layout}}


def find(data, text, limit=20):
    words = [w for w in text.lower().split() if w]
    hits = [a for a in data.get("actions", []) if all(w in f"{a['xmlid']} {a['name']} {a['model']} {a['menu']} {' '.join(a.get('debug_menu_paths', []))}".lower() for w in words)]
    return hits[:limit]


def action_list(data, limit=400):
    """Action XML IDs with verified and other navigation entries for analysis."""
    actions = data.get("actions", [])
    rows = [a for a in actions if a["menu"]][:limit]
    pathless = [a for a in actions if not a["menu"]][:35]
    def route(action):
        debug = "; ".join(action.get("debug_menu_paths") or [])
        return action["menu"] or (f"Developer mode: {debug}" if debug else f"No verified menu: {action['name']}")

    return "\n".join(f"{a['xmlid']} | {route(a)} | {a['model']}" for a in rows + pathless)
