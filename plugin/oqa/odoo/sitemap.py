"""The workspace's map of Odoo: menus and window actions with their XML IDs (built once per workspace and profile, cached),
plus parsed screens cached on first use. Only the slices a case needs go into its context."""
import ast
import hashlib
import json
import time
from pathlib import Path
from threading import Lock

from .. import OqaError, paths
from . import catalog, meta
from .rpc import RpcError

SCREEN_SCHEMA = 8
_screen_cache_lock = Lock()


def _file(ws, profile):
    return paths.ws_dir(ws) / f"sitemap.{profile}.json"


def build(odoo, ws, profile):
    inventory = catalog.collect(odoo)
    actions = [{k: a[k] for k in ("xmlid", "name", "model", "menu", "view_mode", "debug_menu_paths")}
               for a in inventory["actions"] if a["xmlid"]]
    lang = (getattr(odoo, "user_context", None) or {}).get("lang") or ""
    data = {"built": time.strftime("%Y-%m-%d %H:%M"), "version": odoo.server_version(), "profile": profile,
            "lang": lang, "actions": sorted(actions, key=lambda a: (not a["menu"], a["menu"], a["name"])),
            "screens": {}, "catalog": inventory}
    with _screen_cache_lock:
        paths.write_json(_file(ws, profile), data)
    return data


def load(ws, profile):
    return paths.read_json(_file(ws, profile))


def screen(odoo, ws, profile, xmlid, *, include_model_fields_on_error=False):
    data = load(ws, profile) or {"actions": [], "screens": {}}
    cached = data.get("screens", {}).get(xmlid, {})
    current_lang = (getattr(odoo, "user_context", None) or {}).get("lang") or ""
    if cached.get("schema") == SCREEN_SCHEMA and (not current_lang or cached.get("lang") == current_lang):
        return cached
    detail = {**meta.screen(odoo, xmlid, include_model_fields_on_error=include_model_fields_on_error),
              "schema": SCREEN_SCHEMA, "lang": current_lang}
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


def sitemap_hash(data, xmlid=None):
    """Deterministic short SHA-256 of the whole sitemap or one cached screen."""
    if not data:
        return ""
    payload = (data.get("screens") or {}).get(xmlid) if xmlid else {
        "version": data.get("version"),
        "actions": data.get("actions", []),
    }
    if not payload:
        return ""
    raw = json.dumps(payload, sort_keys=True, ensure_ascii=False, default=str).encode("utf-8")
    return hashlib.sha256(raw).hexdigest()[:12]


def i18n_path(ws):
    return paths.ws_dir(ws) / "knowledge" / "i18n.json"


def load_i18n(ws):
    return paths.read_json(i18n_path(ws), {}) or {}


def i18n_extract(odoo, ws, models):
    """Fetch field labels for all active Odoo languages so scripts survive EN/JA/VI switches."""
    try:
        langs = [r["code"] for r in odoo.call("res.lang", "search_read", [[["active", "=", True]]], {"fields": ["code"]})]
    except RpcError:
        langs = ["en_US"]
    data = load_i18n(ws)
    for model in sorted(set(m for m in (models or []) if m)):
        entry = data.setdefault(model, {})
        for lang in langs:
            try:
                fmeta = odoo.call(model, "fields_get", [], {"attributes": ["string", "help"], "context": {**odoo.user_context, "lang": lang}})
            except RpcError:
                continue
            for fname, info in (fmeta or {}).items():
                slot = entry.setdefault(fname, {})
                if info.get("string"):
                    slot[lang] = info["string"]
    paths.write_json(i18n_path(ws), data)
    return data


def profile_matrix(ws, model):
    """Compare cached screens across all profiles of a workspace to find profile-hidden or readonly fields."""
    ws_root = paths.ws_dir(ws)
    by_profile = {}
    for p in sorted(ws_root.glob("sitemap.*.json")):
        prof = p.name[len("sitemap."):-len(".json")]
        smap = paths.read_json(p) or {}
        fields_seen = {}
        for scr in (smap.get("screens") or {}).values():
            if scr.get("model") != model:
                continue
            for vtype in ("form", "list"):
                view = (scr.get("views") or {}).get(vtype) or {}
                for f in view.get("fields", []):
                    fields_seen[f["name"]] = {"invisible": bool(f.get("invisible")), "readonly": bool(f.get("readonly"))}
        if fields_seen:
            by_profile[prof] = fields_seen
    if len(by_profile) < 2:
        return {}
    all_fields = sorted({fn for pf in by_profile.values() for fn in pf})
    diffs = {}
    for fn in all_fields:
        states = {prof: ("missing" if fn not in pf else ("hidden" if pf[fn]["invisible"] else ("readonly" if pf[fn]["readonly"] else "editable")))
                  for prof, pf in by_profile.items()}
        if len(set(states.values())) > 1:
            diffs[fn] = states
    return diffs


def code_constraints(source_dir, models=None):
    """Static AST scan of Odoo Python models for _sql_constraints and @api.constrains (no Odoo import needed)."""
    root = Path(source_dir) if source_dir else None
    if not root or not root.is_dir():
        return {}
    wanted = set(models) if models else None
    found = {}
    for py in root.rglob("*.py"):
        if any(part.startswith(".") or part == "__pycache__" for part in py.parts):
            continue
        try:
            tree = ast.parse(py.read_text(encoding="utf-8-sig", errors="replace"))
        except (OSError, SyntaxError):
            continue
        for node in tree.body:
            if not isinstance(node, ast.ClassDef):
                continue
            model_names = []
            sql_cons = []
            py_cons = []
            for stmt in node.body:
                if isinstance(stmt, ast.Assign):
                    for target in stmt.targets:
                        if isinstance(target, ast.Name) and target.id in ("_name", "_inherit"):
                            try:
                                val = ast.literal_eval(stmt.value)
                            except (ValueError, SyntaxError):
                                val = None
                            if isinstance(val, str):
                                model_names.append(val)
                            elif isinstance(val, (list, tuple)):
                                model_names.extend(x for x in val if isinstance(x, str))
                        elif isinstance(target, ast.Name) and target.id == "_sql_constraints":
                            try:
                                val = ast.literal_eval(stmt.value)
                            except (ValueError, SyntaxError):
                                val = None
                            if isinstance(val, (list, tuple)):
                                for item in val:
                                    if isinstance(item, (list, tuple)) and len(item) >= 3:
                                        sql_cons.append({"name": str(item[0]), "rule": str(item[1]), "message": str(item[2])})
                elif isinstance(stmt, ast.FunctionDef):
                    for dec in stmt.decorator_list:
                        if isinstance(dec, ast.Call) and isinstance(dec.func, ast.Attribute) and dec.func.attr == "constrains":
                            fields = [a.value for a in dec.args if isinstance(a, ast.Constant) and isinstance(a.value, str)]
                            msgs = []
                            for sub in ast.walk(stmt):
                                if isinstance(sub, ast.Raise) and isinstance(sub.exc, ast.Call):
                                    for arg in sub.exc.args[:1]:
                                        if isinstance(arg, ast.Constant) and isinstance(arg.value, str):
                                            msgs.append(arg.value)
                                        elif isinstance(arg, ast.Call) and arg.args and isinstance(arg.args[0], ast.Constant) and isinstance(arg.args[0].value, str):
                                            msgs.append(arg.args[0].value)
                            py_cons.append({"method": stmt.name, "fields": fields, "messages": msgs[:3]})
            for m in dict.fromkeys(model_names):
                if wanted and m not in wanted:
                    continue
                if sql_cons or py_cons:
                    bucket = found.setdefault(m, {"sql": [], "python": []})
                    bucket["sql"].extend(sql_cons)
                    bucket["python"].extend(py_cons)
    return found
