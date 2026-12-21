"""Allowed browser operations and argument validation shared by each execution mode."""
import re


# Each leaf is a fixed OQA API method, its positional argument names, and its
# allowed keyword arguments. Neither the HTTP caller nor JSONL can choose a method.
CALLS = {
    "open": ("o.open", ("action",), ("record",)),
    "menu": ("o.menu", ("path",), ("model",)),
    "switch": ("o.list.switch", ("mode",), ()),
    "back": ("o.back", (), ("label",)),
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
    "dialog.click": ("o.dialog.click", ("label",), ("section",)),
    "expect.count": ("o.expect_count", ("n",), ("current_page",)),
    "expect.rows": ("o.expect_rows", (), ("contains", "absent")),
    "expect.field": ("o.expect_field", ("name",), ("equals", "contains", "matches", "empty")),
    "expect.text": ("o.expect_text", ("text",), ()),
    "expect.absent": ("o.expect_absent", (), ("button", "text", "field")),
    "expect.visible": ("o.expect_visible", (), ("button", "field", "view")),
    "shot": ("o.shot", ("caption",), ()),
    "data.key": ("data.key", ("label",), ()),
    "data.create": ("data.create", ("model",), ("key",)),
    "data.pick": ("data.pick", ("model",), ("domain", "field", "index", "relation_id")),
}
NESTED = {"row", "line", "dialog", "expect", "data", "record"}
LOCAL = {"snapshot", "state", "close", "sessions", "record", "compile"}
VERBS = {key.split(".")[0] for key in CALLS} | LOCAL
_VALUES = {"set", "line.set", "line.add", "data.create"}
_FIELD = re.compile(r"[a-zA-Z][a-zA-Z_0-9]*\Z")
_IDENT = re.compile(r"[a-zA-Z][a-zA-Z_0-9.]*\Z")
_TRUE_FALSE = {"enabled", "selected", "open_unique", "current_page", "expect_error", "empty", "confirm",
               "accepted", "relation_id"}


def command_name(command, args):
    if command in NESTED:
        leaf = args.get("op")
        if isinstance(leaf, str):
            return f"{command}.{leaf}"
    return command


def write_command(command, args):
    name = command_name(command, args)
    return name not in {"snapshot", "state", "sessions", "shot", "data.key", "data.pick", "record.status"} and not name.startswith("expect.")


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
    for key in _TRUE_FALSE & args.keys():
        if args[key] is not None and type(args[key]) is not bool:
            raise ValueError(f"{key} must be a JSON boolean")
    for key in ("name", "field", "model", "button"):
        if key in args and (not isinstance(args[key], str) or not _IDENT.fullmatch(args[key])):
            raise ValueError(f"Invalid technical identifier for {key}")
    if name == "open" and (not isinstance(args["action"], str) or not _IDENT.fullmatch(args["action"]) or "." not in args["action"]):
        raise ValueError("open requires an Odoo action XML ID")
    if name in {"click", "tab"} and bool(args.get("name")) == bool(args.get("label")):
        raise ValueError(f"{name} requires exactly one name or label")
    if name == "expect.count" and (type(args["n"]) is not int or args["n"] < 0):
        raise ValueError("n must be a nonnegative integer")
    choices = {"expect.field": {"equals", "contains", "matches", "empty"},
               "expect.visible": {"button", "field", "view"}, "expect.absent": {"button", "field", "text"}}
    if name in choices and len(choices[name] & args.keys()) != 1:
        raise ValueError(f"{name} requires exactly one of {', '.join(sorted(choices[name]))}")
    if name == "expect.rows" and (not any(args.get(key) for key in ("contains", "absent")) or any(
            not isinstance(args[key], list) or not all(isinstance(value, str) and value for value in args[key])
            for key in ("contains", "absent") if key in args)):
        raise ValueError("expect rows needs a contains or absent array of text")
    values = args.get("values", {})
    if name in _VALUES and (not isinstance(values, dict) or ("values" not in args and name == "set") or
                            any(not _FIELD.fullmatch(key) or key in {*positional, *optional} for key in values)):
        raise ValueError(f"{name} requires a nonempty values object with technical field names")
    if name == "save" and args.get("expect_error"):
        return "o.expect_save_refused", [], {}
    supplied = {key: args[key] for key in optional if key in args}
    if name == "expect.field" and "equals" in supplied and supplied["equals"] is None:
        supplied = {"empty": True}
    if name == "save":
        supplied["retry_obscured"] = False
    return path, [args.get(key) for key in positional], {**supplied, **values}
