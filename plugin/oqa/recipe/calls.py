"""How each recipe operation calls the Odoo UI library (`o.*`), and the argument checks done before it is called."""
import os

from .ops import BOOLEAN, FIELD, IDENT, ONE_OF, TECHNICAL, TEXT_LISTS, check_new_args, check_text_lists

# Each leaf is a fixed OQA API method, its positional argument names, and its
# allowed keyword arguments. Neither the HTTP caller nor JSONL can choose a method.
CALLS = {
    "open": ("o.open", ("action",), ("record",)),
    "menu": ("o.menu", ("path",), ("model",)),
    "switch": ("o.list.switch", ("mode",), ()),
    "back": ("o.back", (), ("label",)),
    "reload": ("o.reload", (), ()),
    "search": ("o.list.search", ("field", "value"), ("label", "open_unique")),
    "where": ("o.list.where", ("field", "operator", "value"), ()),
    "filter": ("o.list.filter", ("label",), ("enabled", "option")),
    "group": ("o.list.group", ("label",), ("enabled", "option")),
    "clear": ("o.list.clear", (), ()),
    "row.open": ("o.list.open_row", ("text",), ()),
    "row.select": ("o.list.select_row", ("text",), ("selected",)),
    "new": ("o.new", (), ()),
    "set": ("o.form.set", (), ()),
    "save": ("o.form.save", (), ("expect_error",)),
    "discard": ("o.form.discard", (), ()),
    "line.set": ("o.form.lines.set", ("field",), ("row",)),
    "line.add": ("o.form.lines.add", ("field",), ("replace_tags", "control")),
    "line.remove": ("o.form.lines.remove", ("field", "record"), ("row",)),
    "tab": ("o.notebook.open", (), ("name", "label", "notebook")),
    "click": ("o.click", (), ("name", "label", "confirm")),
    "action-menu": ("o.action_menu", ("label",), ("confirm",)),
    "dialog.confirm": ("o.dialog.confirm", (), ("accepted",)),
    "dialog.choose": ("o.dialog.choose_record", ("text",), ()),
    "dialog.choose_many": ("o.dialog.choose_records", ("texts",), ()),
    "upload": ("o.form.upload", ("name", "file"), ()),
    "chatter.note": ("o.chatter.log_note", ("text",), ()),
    "expect.chatter": ("o.expect_chatter_message", ("text",), ("search", "note", "visible")),
    "dialog.click": ("o.dialog.click", ("label",), ("section",)),
    "expect.count": ("o.expect_count", ("n",), ("current_page",)),
    "expect.rows": ("o.expect_rows", (), ("contains", "absent")),
    "expect.record": ("o.expect_record", ("text",), ("exists", "field", "filter", "domain")),
    "expect.rpc": ("o.rpc_checks.expect_rpc", ("column", "model", "domain", "field"), ()),
    "expect.field": ("o.expect_field", ("name",), ("equals", "contains", "matches", "empty", "shown")),
    "expect.text": ("o.expect_text", ("text",), ()),
    "expect.absent": ("o.expect_absent", (), ("button", "text", "field")),
    "expect.visible": ("o.expect_visible", (), ("button", "field", "view")),
    "label.fill": ("o.control.label_fill", ("label", "value"), ()),
    "label.choose": ("o.control.label_choose", ("label", "option"), ()),
    "row.click": ("o.list.click_in_row", ("text", "label"), ()),
    "download": ("o.download_file", ("label",), ()),
    "expect.file": ("o.expect_file", (), ("contains", "absent", "count", "split", "header", "rows", "filename")),
    "shot": ("o.shot", ("caption",), ()),
    "expect.columns": ("o.expect_columns", ("labels",), ()),
    "expect.sorted": ("o.expect_sorted", ("field",), ("direction",)),
    "expect.choices": ("o.expect_choices", ("source", "contains"), ("unique",)),
    "expect.state": ("o.expect_field_state", ("name",), ("visible", "readonly", "required")),
    "expect.control": ("o.expect_control_state", ("label",), ("visible", "enabled")),
    "expect.page": ("o.expect_page", ("first", "last", "total"), ()),
    "expect.groups": ("o.expect_groups", ("counts",), ()),
    "read.count": ("o.read_count", (), ()),
    "sort": ("o.list.sort", ("field",), ("direction",)),
    "pager": ("o.list.page_to", ("first",), ("last",)),
    "group_by": ("o.list.group_by", ("field",), ()),
    "filter.fields": ("o.list.filter_fields", (), ()),
    "favorite": ("o.list.favorite", ("label",), ("enabled",)),
    "favorite.save": ("o.list.save_favorite", ("label",), ("default", "shared")),
    "favorite.delete": ("o.list.delete_favorite", ("label",), ()),
    "press": ("o.press", ("key",), ("times",)),
    "expect.tooltip": ("o.expect_tooltip", ("text", "contains"), ()),
    "export.fields": ("o.export_fields", (), ()),
    "export.add_all": ("o.export_add_all", (), ()),
    "playwright": ("o.script.playwright", ("code", "why"), ()),
    "expect.playwright": ("o.script.expect_playwright", ("code", "why"), ("highlight",)),
    "hold": ("o.script.hold", ("method",), ()),
    "release": ("o.script.release", (), ()),
    "window": ("o.window", ("number",), ()),
    "account": ("o.account", ("profile",), ()),
}
_VALUES = {"set", "line.set", "line.add"}


def call_for(name, args):
    if name not in CALLS:
        raise ValueError(f"Unknown command: {name}")
    path, positional, optional = CALLS[name]
    allowed = set(positional) | set(optional) | {"op"}
    if name in _VALUES:
        allowed.add("values")
    unknown = args.keys() - allowed
    missing = [key for key in positional if key not in args and not (name == "line.remove" and key == "record")]
    if unknown or missing:
        raise ValueError(f"{name}: unknown arguments {sorted(unknown)}; missing arguments {missing}")
    for key in BOOLEAN & args.keys():
        if args[key] is not None and type(args[key]) is not bool:
            raise ValueError(f"{key} must be a JSON boolean")
    for key in TECHNICAL:
        if key in args and (not isinstance(args[key], str) or not IDENT.fullmatch(args[key])):
            raise ValueError(f"Invalid technical identifier for {key}")
    if name == "dialog.choose_many" and (not isinstance(args["texts"], list) or not args["texts"] or not all(isinstance(t, str) and t for t in args["texts"])):
        raise ValueError("dialog.choose_many needs a list of record texts")
    if name == "upload" and (not isinstance(args["file"], str) or not os.path.isabs(args["file"])):
        raise ValueError("upload needs the absolute path of the file")
    if name == "open" and (not isinstance(args["action"], str) or not IDENT.fullmatch(args["action"]) or "." not in args["action"]):
        raise ValueError("open requires an Odoo action XML ID")
    if name in {"click", "tab"} and bool(args.get("name")) == bool(args.get("label")):
        raise ValueError(f"{name} requires exactly one name or label")
    if name == "expect.count" and (type(args["n"]) is not int or args["n"] < 0):
        raise ValueError("n must be a nonnegative integer")
    if name in ONE_OF and len(ONE_OF[name] & args.keys()) != 1:
        raise ValueError(f"{name} requires exactly one of {', '.join(sorted(ONE_OF[name]))}")
    if name in TEXT_LISTS:
        check_text_lists(name, args)
    check_new_args(name, args)
    values = args.get("values", {})
    if name in _VALUES and (not isinstance(values, dict) or ("values" not in args and name == "set") or
                            any(not FIELD.fullmatch(key) or key in {*positional, *optional} for key in values)):
        raise ValueError(f"{name} requires a nonempty values object with technical field names")
    if name == "save" and args.get("expect_error"):
        return "o.expect_save_refused", [], {}
    supplied = {key: args[key] for key in optional if key in args}
    if name == "expect.field" and "equals" in supplied and supplied["equals"] is None:
        supplied = {"empty": True}
    if name == "save":
        supplied["retry_obscured"] = False
    return path, [args.get(key) for key in positional], {**supplied, **values}
