"""Explore an active Odoo page with single operations or a short ordered batch."""
from ..ui.errors import ToolError
from ..ui.js import RECORD_VIEWS
from .inspection import capture

MAX_ACTIONS = 6
_ARGUMENTS = {
    "inspect": (),
    "sitemap": ("text",),
    "screen": ("xmlid",),
    "tabs": (),
    "breadcrumbs": (),
    "smart_buttons": (),
    "action_items": (),
    "filter": ("label",),
    "search_menu": ("kind",),
    "search_options": ("kind", "parent"),
    "search_favorites": (),
    "group": ("label",),
    "group_by": ("field",),
    "group_paths": (),
    "where": ("field", "operator", "value"),
    "sort": ("field", "direction"),
    "facets": (),
    "columns": (),
    "selection_count": (),
    "hierarchy_nodes": (),
    "pending_activities": (),
    "chatter_messages": (),
    "chatter_search": ("text",),
    "chatter_close_search": (),
    "chatter_attachments": (),
    "chatter_following": (),
    "picker_page": ("direction",),
    "picker_page_range": (),
    "embedded_page_range": ("field",),
    "embedded_page": ("field", "direction"),
    "panel_options": (),
    "panel_select": ("section", "label"),
    "kanban_quick_fields": ("group",),
    "kanban_groups": (),
    "kanban_load_more": ("group",),
    "kanban_progress": ("group",),
    "kanban_selected": ("text",),
    "kanban_actions": ("text",),
    "kanban_color_options": ("text",),
    "companies": (),
    "calendar_period": (),
    "calendar_events": (),
    "calendar_goto": ("date", "scale"),
    "calendar_details": ("text", "date"),
    "calendar_filters": (),
    "calendar_more": ("date",),
    "calendar_year_day": ("date",),
    "graph_points": (),
    "graph_settings": (),
    "graph_legend": (),
    "pivot_headers": (),
    "report_measures": (),
    "import_columns": (),
    "import_feedback": (),
    "export_columns": (),
    "clear": (),
    "search": ("field", "value"),
    "open_row": ("text",),
    "switch": ("view",),
    "page": ("direction",),
    "page_range": (),
    "read_field": ("field",),
    "color_options": ("field",),
    "image_info": ("field",),
    "properties": ("field",),
    "property_value": ("field", "label"),
    "favorite_state": ("text", "field"),
    "field_state": ("field",),
    "date_range": ("field",),
    "status_steps": ("field",),
    "bulk_preview": (),
    "open_search_more": ("field",),
    "dialog_records": (),
    "dialog_search": ("label", "value"),
    "dialog_choose_record": ("text",),
    "options": ("field",),
    "control": ("label", "scope", "role"),
    "control_state": ("label", "scope", "role"),
    "input_labels": ("scope",),
    "label_value": ("label", "scope"),
    "label_options": ("label", "scope"),
    "label_fill": ("label", "value", "scope"),
    "label_choose": ("label", "option", "scope"),
    "toggle": ("label", "scope", "role"),
    "fill": ("field", "value"),
    "choose": ("field", "label"),
    "press": ("field", "key"),
}


def _validate(command):
    action = command.get("action") if isinstance(command, dict) else None
    if action == "tab":
        target = {key: command[key] for key in ("name", "label") if key in command}
        notebook = command.get("notebook")
        if (set(command) <= {"action", "label", "name", "notebook"} and len(target) == 1
                and all(isinstance(v, str) and 0 < len(v.strip()) <= 500 for v in target.values())
                and (notebook is None or type(notebook) is int and notebook > 0
                     or isinstance(notebook, str) and 0 < len(notebook.strip()) <= 500)):
            return action, {**target, "notebook": notebook}
        raise ToolError("A tab probe requires one label or technical name and an optional notebook.")
    if action == "page_to":
        scope = command.get("scope", "main")
        first, last, field = command.get("first"), command.get("last"), command.get("field")
        if (set(command) <= {"action", "scope", "first", "last", "field"}
                and scope in ("main", "picker", "embedded", "form")
                and type(first) is int and first > 0
                and (last is None or scope != "form" and type(last) is int and last >= first)
                and (isinstance(field, str) and 0 < len(field.strip()) <= 500 if scope == "embedded" else field is None)):
            return action, (scope, first, last, field)
        raise ToolError("A page jump needs a positive integer range and a field only for the embedded scope.")
    names = _ARGUMENTS.get(action) if isinstance(action, str) else None
    if names is None or set(command) != {"action", *names} or any(
        not isinstance(command[name], str) or len(command[name]) > 500 or (name != "value" and not command[name].strip())
        for name in names
    ):
        raise ToolError("Unsupported browser exploration request.")
    return action, [command[name] for name in names]


def _odoo_map(o, action, value):
    """The Odoo map of this profile: actions matching words, or one screen's fields, tables and buttons."""
    from ..odoo import meta, sitemap
    ws, profile = getattr(o, "ws", None), getattr(o, "profile", None) or "admin"
    if action == "sitemap":
        data = sitemap.load(ws, profile) or {}
        return [f"{a['xmlid']} | {a['menu'] or a['name']} | {a['model']}" for a in sitemap.find(data, str(value), limit=12)]
    return meta.describe(sitemap.screen(o.rpc, ws, profile, str(value)))[:6000]


def _operation(o, action, args):
    if action in {"sitemap", "screen"}:
        return lambda: _odoo_map(o, action, args[0]), False
    if action == "inspect":
        return None, False
    if action in {"search_menu", "search_options"}:
        return lambda: o.list.search_menu_items(args[0], parent=args[1] if len(args) > 1 else None), True
    if action == "search_favorites":
        return o.list.search_favorites, True
    if action in {"color_options", "image_info", "favorite_state", "properties", "property_value"}:
        reads = {"color_options": o.form.color_options, "image_info": o.form.image_info,
                 "favorite_state": o.list.favorite_state, "properties": o.form.properties,
                 "property_value": o.form.property_value}
        return lambda: reads[action](*args), action == "color_options"
    if action == "breadcrumbs":
        return o.control.breadcrumbs, False
    if action == "smart_buttons":
        return o.form.smart_buttons, True
    if action == "action_items":
        return o.control.action_items, True
    if action == "kanban_groups":
        return o.list.kanban_groups, False
    if action == "kanban_load_more":
        return lambda: o.list.kanban_load_more(*args), True
    if action in {"kanban_progress", "kanban_selected", "kanban_actions", "kanban_color_options"}:
        reads = {"kanban_progress": o.list.kanban_progress, "kanban_selected": o.list.kanban_selected,
                 "kanban_actions": o.list.kanban_actions, "kanban_color_options": o.list.kanban_color_options}
        return lambda: reads[action](*args), action in {"kanban_actions", "kanban_color_options"}
    if action == "picker_page":
        return lambda: o.dialog.page(*args), True
    if action == "page_to":
        scope, first, last, field = args
        if scope == "picker":
            return lambda: o.dialog.page_to(first, last), True
        if scope == "embedded":
            return lambda: o.form.lines.page_to(field, first, last), True
        if scope == "form":
            return lambda: o.form.page_to(first), True
    if action == "embedded_page":
        return lambda: o.form.lines.page(*args), True
    if action == "embedded_page_range":
        return lambda: o.form.lines.page_range(*args), False
    if action in {"panel_options", "panel_select", "kanban_quick_fields"}:
        operations = {"panel_options": o.list.panel_options, "panel_select": o.list.panel_select,
                      "kanban_quick_fields": o.list.kanban_quick_fields}
        return lambda: operations[action](*args), True
    if action == "calendar_goto":
        return lambda: o.list.calendar_goto(args[0], scale=args[1]), True
    if action == "calendar_details":
        return lambda: o.list.calendar_details(args[0], on=args[1]), True
    if action in {"calendar_filters", "calendar_more", "calendar_year_day"}:
        operations = {"calendar_filters": o.list.calendar_filters, "calendar_more": o.list.calendar_more,
                      "calendar_year_day": o.list.calendar_year_day}
        return lambda: operations[action](*args), True
    if action in {"date_range", "status_steps", "bulk_preview"}:
        reads = {"date_range": o.form.date_range, "status_steps": o.form.status_steps,
                 "bulk_preview": o.list.bulk_preview}
        return lambda: reads[action](*args), False
    if action in {"chatter_messages", "chatter_search", "chatter_close_search", "chatter_attachments",
                  "chatter_following"}:
        operations = {"chatter_messages": o.chatter.messages, "chatter_search": o.chatter.search,
                      "chatter_close_search": o.chatter.close_search, "chatter_attachments": o.chatter.attachments,
                      "chatter_following": o.chatter.following}
        return lambda: operations[action](*args), action not in {"chatter_messages", "chatter_following"}
    if action in {"picker_page_range", "hierarchy_nodes", "pending_activities"}:
        reads = {"picker_page_range": o.dialog.page_range, "hierarchy_nodes": o.list.hierarchy_nodes,
                 "pending_activities": o.activity.pending}
        return reads[action], False
    if action == "report_measures":
        return o.list.report_measures, True
    if action in {"companies", "calendar_period", "calendar_events", "graph_points", "graph_settings",
                  "graph_legend", "pivot_headers",
                  "import_columns", "import_feedback", "export_columns"}:
        reads = {"companies": o.control.companies, "calendar_period": o.list.calendar_period,
                 "calendar_events": o.list.calendar_events, "graph_points": o.list.graph_points,
                 "graph_settings": o.list.graph_settings, "graph_legend": o.list.graph_legend,
                 "pivot_headers": o.list.pivot_headers,
                 "import_columns": o.list.import_columns, "import_feedback": o.list.import_feedback,
                 "export_columns": o.dialog.export_columns}
        return reads[action], False
    if action in {"open_search_more", "dialog_records", "dialog_search", "dialog_choose_record"}:
        operations = {"open_search_more": o.form.open_search_more, "dialog_records": o.dialog.records,
                      "dialog_search": o.dialog.search_records, "dialog_choose_record": o.dialog.choose_record}
        return lambda: operations[action](*args), action != "dialog_records"
    if action in {"input_labels", "label_value", "label_options", "label_fill", "label_choose"}:
        operations = {"input_labels": o.control.input_labels, "label_value": o.control.label_value,
                      "label_options": o.control.label_options, "label_fill": o.control.label_fill,
                      "label_choose": o.control.label_choose}
        return lambda: operations[action](*args[:-1], scope=args[-1]), action not in {"input_labels", "label_value"}
    if action in {"control", "control_state", "toggle"}:
        label, scope, role = args
        if action == "control_state":
            return lambda: o.control.state(label, scope=scope, role=role), False
        details = o.control.inspect(label, scope=scope, role=role)
        if action == "control":
            return lambda: details, False
        if details["expanded"] not in {"true", "false"} or role != "button":
            raise ToolError("Probe toggle requires a button advertising aria-expanded. Replay other clicks in the script.")
        return lambda: o.control.click(label, scope=scope, role=role), True
    if action in {"read_field", "field_state", "options", "fill", "choose", "press"}:
        if action == "press" and args[1] not in {"Escape", "ArrowUp", "ArrowDown"}:
            raise ToolError("Replay submission or focus-changing keys in the script.")
        # Reading choices may dismiss an open overlay and editing may trigger onchange.
        operations = {"read_field": o.form.value, "field_state": o.form.field_state, "options": o.control.options,
                      "fill": o.control.fill, "choose": o.control.choose, "press": o.control.press}
        return lambda: operations[action](*args), action not in {"read_field", "field_state"}
    if action == "tabs":
        return o.notebook.tabs, False
    if action == "tab":
        return lambda: o.notebook.open(**args), True

    if (o.scope() is not o.page or o.visible(".o_form_dirty", o.page, timeout=0)
            or not o.visible(RECORD_VIEWS, o.page, timeout=0)):
        raise ToolError("Browser exploration navigation requires a main records view outside dialogs and unsaved forms.")
    if action == "page_to":
        return lambda: o.list.page_to(first, last), True
    if action == "switch" and args[0] not in {"list", "kanban"}:
        raise ToolError("Only list and kanban views are supported during browser exploration.")
    if action in {"filter", "group", "group_by", "where", "search", "facets", "clear"} and not o.visible(
            ".o_control_panel .o_searchview_input", o.page, timeout=0):
        raise ToolError("The main records search bar is not visible.")
    operations = {"filter": o.list.filter, "group": o.list.group, "group_by": o.list.group_by, "group_paths": o.list.group_paths,
                  "where": o.list.where, "sort": o.list.sort, "facets": o.list.facets, "columns": o.list.columns,
                  "clear": o.list.clear, "selection_count": o.list.selection_count,
                  "search": o.list.search, "open_row": o.list.open_row,
                  "switch": o.list.switch, "page": o.list.page, "page_range": o.list.page_range}
    return lambda: operations[action](*args), action not in {"page_range", "facets", "columns", "selection_count", "group_paths"}


def apply(live, command, sequence):
    """Execute sequentially on the same page and return observations plus the final snapshot."""
    changed, edited, outcomes, error = False, False, [], ""
    try:
        batch = command if isinstance(command, list) else [command]
        if not 1 <= len(batch) <= MAX_ACTIONS:
            raise ToolError(f"A probe accepts one to {MAX_ACTIONS} operations.")
        operations = [_validate(item) for item in batch]
        for action, args in operations:
            run, mutates = _operation(live.o, action, args)
            changed |= mutates
            edited |= action in {"fill", "choose", "label_fill", "label_choose", "dialog_choose_record"}
            value = run() if run else None
            outcomes.append({"action": action, "value": value})
    except Exception as exc:
        error = f"Operation {len(outcomes) + 1}: {exc}"
    return {"changed": changed, "edited": edited, "error": error, "actions": outcomes,
            "inspection": capture(live, suffix=f"-probe{sequence}")}


def map_lookup(command, rpc, ws, profile):
    """Answer sitemap and screen probes while the script is being written, before any browser is open."""
    from types import SimpleNamespace

    o = SimpleNamespace(ws=ws, profile=profile, rpc=rpc)
    out = []
    for item in (command if isinstance(command, list) else [command])[:MAX_ACTIONS]:
        action = item.get("action") if isinstance(item, dict) else None
        if action not in ("sitemap", "screen"):
            out.append({"action": action, "error": "No browser is open while the script is written: only sitemap and screen work now."})
            continue
        try:
            out.append({"action": action, "value": _odoo_map(o, action, item.get("text" if action == "sitemap" else "xmlid", ""))})
        except Exception as error:                                   # noqa: BLE001 - reported to the agent
            out.append({"action": action, "error": str(error)[:300]})
    return out
