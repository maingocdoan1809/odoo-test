"""oqa survey ACTION: look at every view of an action, and what a form requires, before entering any data. Reads only.

Per view type (form, list, search, kanban, calendar, pivot, graph, activity): fields, buttons, tabs, filters and the attributes that change
behaviour. For the form: the fields required always, the fields required under a condition, and the Python constraints found in the
Odoo source folder. Labels come in every language active on Odoo, with the domain of each ready filter. The result is also saved in `<workspace>/surveys/<action>.json`.
"""
from .. import home, workspace
from ..odoo import constraints, formplan, meta, sitemap
from ..ui.shadow import action_defaults
from .output import emit


def _field_row(field):
    return {k: field.get(k) for k in ("name", "label", "type", "relation", "required", "readonly", "invisible", "domain") if field.get(k) not in (None, "")}


def _view_summary(view):
    """The parts of one parsed view an agent needs to write recipe commands."""
    pages = [{"notebook": book.get("name") or "", "page": page.get("name") or "", "label": page.get("label") or "",
              "invisible": page.get("invisible"), "fields": [f["name"] for f in page.get("fields") or []]}
             for book in view.get("notebooks") or [] for page in book.get("pages") or []]
    return {"fields": [_field_row(f) for f in view.get("fields") or []], "buttons": view.get("buttons") or [],
            "filters": view.get("filters") or [], "tabs": pages, "attrs": view.get("attrs") or {}}


def _form_requirements(rpc, xmlid, model, form):
    """The always and conditionally required fields as the form simulation sees them on a new record. Returns (rows, note)."""
    try:
        return formplan.plan(rpc, model, form, [], context=action_defaults(rpc, xmlid))["requirements"], ""
    except Exception as error:     # the simulation is an aid: a form it cannot open must not stop the survey
        return [], f"form simulation unavailable: {type(error).__name__}: {str(error)[:160]}"


def _add_labels(rpc, xmlid, views):
    """Give each field, button and filter its label in every active language: {"en_US": "Archived", "ja_JP": "アーカイブ済"}. Returns a note when
    it cannot. Items are matched by name and by their place among the items of that name, because a filter may have no name."""
    def keyed(items):
        seen = {}
        for item in items:
            seen[item["name"]] = seen.get(item["name"], -1) + 1
            yield (item["name"], seen[item["name"]]), item

    try:
        codes = sorted(row["code"] for row in rpc.search_read("res.lang", [["active", "=", True]], ["code"]))
        for code in codes:
            translated = meta.screen(rpc.in_lang(code), xmlid)["views"]
            for kind, view in views.items():
                for part in ("fields", "buttons", "filters"):
                    there = dict(keyed(translated.get(kind, {}).get(part) or []))
                    for key, item in keyed(view[part]):
                        if there.get(key, {}).get("label"):
                            item.setdefault("labels", {})[code] = there[key]["label"]
    except Exception as error:     # an aid, like the form simulation: the survey is still useful in one language
        return f"labels in one language only: {type(error).__name__}: {str(error)[:160]}"
    return ""


def _named(item):
    labels = item.get("labels") or {"": item.get("label") or ""}
    return f"{item['name'] or '(no name)'}  " + " / ".join(f"{code} {label!r}".strip() for code, label in labels.items() if label)


def _search_lines(view):
    """What the search box and its menu offer, in the words on screen: a testcase names a filter by its label."""
    ready = [f for f in view["filters"] if not f.get("group_by")]
    groups = [f for f in view["filters"] if f.get("group_by")]
    out = ["  filters:" + ("" if ready else " none")]
    out += [f"    {_named(f)}" + (f"  domain {f['domain']}" if f.get("domain") else "") + (f"  by period of {f['date']}" if f.get("date") else "") for f in ready]
    out += ["  group by:" + ("" if groups else " none (only Odoo's Custom Group)")]
    out += [f"    {_named(f)}" + (f"  field {f['group_field']}" if f.get("group_field") else "") for f in groups]
    return [*out, "  search fields:" + ("" if view["fields"] else " none"), *(f"    {_named(f)}" for f in view["fields"])]


def collect(rpc, ws, env, profile, xmlid, source_dir=""):
    shown = sitemap.screen(rpc, ws, profile, xmlid, env=env)
    views = shown.get("views") or {}
    result = {"action": xmlid, "model": shown["model"], "view_modes": shown.get("view_modes"), "default_view": shown.get("default_view"),
              "new_visible": shown.get("new_visible"), "views": {kind: _view_summary(view) for kind, view in views.items()}}
    if "form" in views:
        result["requirements"], note = _form_requirements(rpc, xmlid, shown["model"], views["form"])
        result["notes"] = [note] if note else []
    if views and (note := _add_labels(rpc, xmlid, result["views"])):
        result.setdefault("notes", []).append(note)
    found = constraints.scan(source_dir, [shown["model"]]).get(shown["model"]) if source_dir else None
    result["constraints"] = found or {"sql": [], "python": []}
    result["constraints_source"] = source_dir or ""
    home.write_json(home.workspace_dir(ws) / "surveys" / f"{xmlid}.json", result)
    return result


def render(result):
    out = [f"{result['action']}  model {result['model']}  views {', '.join(result['view_modes'] or [])}  opens in {result['default_view']}"
           f"  New button {'visible' if result['new_visible'] else 'not shown'}"]
    for kind, view in result["views"].items():
        out.append(f"\n== {kind} view: {len(view['fields'])} fields, {len(view['buttons'])} buttons, {len(view['filters'])} filters"
                   + (f", attrs {view['attrs']}" if view["attrs"] else ""))
        if kind in ("list", "kanban", "calendar", "pivot", "graph", "activity"):
            out.append("  columns/fields: " + ", ".join(f["name"] for f in view["fields"] if f.get("invisible") not in ("1", True)))
        if kind in ("kanban", "calendar", "pivot", "graph"):
            out.append("  how it behaves: " + (", ".join(f"{k}={v}" for k, v in view["attrs"].items()) or "defaults"))
            out += [f"  button {b['name']:<34} {b.get('label') or '':<28} type {b.get('type')}" for b in view["buttons"]]
        if kind == "search":
            out += _search_lines(view)
        if kind == "form":
            out += [f"  button {b['name']:<34} {b.get('label') or '':<28} type {b.get('type')}" + (f"  hidden if {b['invisible']}" if b.get("invisible") else "")
                    for b in view["buttons"]]
            out += [f"  tab {t['page'] or t['label']:<24} {t['label']:<24} {len(t['fields'])} fields" + (f"  hidden if {t['invisible']}" if t.get("invisible") else "")
                    for t in view["tabs"]]
    rows = result.get("requirements") or []
    if rows:
        out.append("\n== form requirements")
        out.append("  always required: " + (", ".join(r["field"] for r in rows if r["always"]) or "none"))
        out += [f"  required when {r['field']:<30} if {r['expression']}" for r in rows if not r["always"]]
    out += [f"  note: {n}" for n in result.get("notes") or []]
    cons = result["constraints"]
    out.append("\n== Python constraints" + (f" (from {result['constraints_source']})" if result["constraints_source"] else ""))
    if not result["constraints_source"]:
        out.append("  no source folder: oqa workspace source NAME PATH, or --source PATH. Without it, server-side rules show up only as Odoo errors on save.")
    out += [f"  SQL {c['name']}: {c['rule']}  ->  {c['message']}" for c in cons["sql"]]
    out += [f"  {c['method']} on {', '.join(c['fields']) or '?'}  ->  {' | '.join(c['messages']) or 'no message'}" for c in cons["python"]]
    return "\n".join(out)


def add_parser(sub):
    parser = sub.add_parser("survey", help="survey the views and required fields of an action before entering data")
    parser.add_argument("xmlid", help="action XML ID, for example sale.action_quotations")
    parser.add_argument("--ws", required=True)
    parser.add_argument("--env", default="main")
    parser.add_argument("--profile", default="admin")
    parser.add_argument("--source", help="Odoo source folder to scan for Python constraints (default: the workspace source)")
    parser.set_defaults(run=run)


def run(args):
    data = workspace.load(args.ws)
    result = collect(workspace.rpc(args.ws, args.env, args.profile), args.ws, args.env, args.profile, args.xmlid,
                            args.source or data.get("source_dir") or "")
    emit(args, result, [render(result)])
