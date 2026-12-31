"""The UI operations a recipe may use, and the arguments each accepts. Anything else is rejected before a browser opens."""
import os
import re

from ..ui.script import parse

# op -> (required arguments, optional arguments)
OPS = {
    "open": (("action",), ("record",)),
    "menu": (("path",), ("model",)),
    "switch": (("mode",), ()),
    "back": ((), ("label",)),
    "reload": ((), ()),
    "search": (("field", "value"), ("label", "open_unique")),
    "where": (("field", "operator", "value"), ()),
    "filter": (("label",), ("enabled", "option")),
    "group": (("label",), ("enabled", "option")),
    "clear": ((), ()),
    "row.open": (("text",), ()),
    "row.select": (("text",), ("selected",)),
    "new": ((), ()),
    "set": (("values",), ()),
    "save": ((), ("expect_error",)),
    "discard": ((), ()),
    "line.set": (("field", "values"), ("row",)),
    "line.add": (("field",), ("values", "control")),
    "line.remove": (("field",), ("row", "record")),
    "tab": ((), ("name", "label", "notebook")),
    "click": ((), ("name", "label", "confirm")),
    "action-menu": (("label",), ("confirm",)),
    "dialog.confirm": ((), ("accepted",)),
    "dialog.choose": (("text",), ()),
    "dialog.choose_many": (("texts",), ()),
    "upload": (("name", "file"), ()),
    "chatter.note": (("text",), ()),
    "expect.chatter": (("text",), ("search", "note", "visible")),
    "dialog.click": (("label",), ("section",)),
    "read": (("field",), ()),
    "expect.count": (("n",), ("current_page",)),
    "expect.rows": ((), ("contains", "absent")),
    "expect.record": (("text",), ("exists", "field", "filter", "domain")),
    "expect.rpc": (("column", "model", "domain", "field"), ()),
    "expect.field": (("name",), ("equals", "contains", "matches", "empty", "shown")),
    "expect.text": (("text",), ()),
    "expect.absent": ((), ("button", "text", "field")),
    "expect.visible": ((), ("button", "field", "view")),
    "label.fill": (("label", "value"), ()),
    "label.choose": (("label", "option"), ()),
    "row.click": (("text", "label"), ()),
    "download": (("label",), ()),
    "expect.file": ((), ("contains", "absent", "count", "split", "header", "rows", "filename")),
    "expect.columns": (("labels",), ()),
    "expect.sorted": (("field",), ("direction",)),
    "expect.choices": (("source", "contains"), ("unique",)),
    "expect.state": (("name",), ("visible", "readonly", "required")),
    "expect.control": (("label",), ("visible", "enabled")),
    "expect.page": (("first", "last", "total"), ()),
    "expect.groups": (("counts",), ()),
    "read.count": ((), ()),
    "sort": (("field",), ("direction",)),
    "pager": (("first",), ("last",)),
    "group_by": (("field",), ()),
    "filter.fields": ((), ()),
    "favorite": (("label",), ("enabled",)),
    "favorite.save": (("label",), ("default", "shared")),
    "favorite.delete": (("label",), ()),
    "press": (("key",), ("times",)),
    "expect.tooltip": (("text", "contains"), ()),
    "export.fields": ((), ()),
    "export.add_all": ((), ()),
    "window": (("number",), ()),
    # Loading screens: the server call stays unanswered between the two, so checks and pictures see the screen blocked.
    "hold": (("method",), ()),
    "release": ((), ()),
    "account": (("profile",), ()),
    "shot": (("caption",), ()),
    "look": (("ask",), ("full",)),
    # Screens a project draws itself: any Playwright code on the open page (ui/script.py).
    "playwright": (("code", "why"), ()),
    "expect.playwright": (("code", "why"), ("highlight",)),
}
RUN_KEY = "{run}"                                          # in any text argument: replaced by the key of the attempt, so names never repeat
TAG_KEY = "{tag}"                                          # replaced by the end of the session id and the case id: others on a shared server see whose record it is
NUM_KEY = re.compile(r"\{num([+-]\d{1,2})?\}")            # a whole number of the attempt, for fields that hold a unique number: {num}, {num+3}, {num-1}
NO_WRITE = {"look", "read", "read.count", "shot", "tab", "search", "where", "filter", "group", "clear", "sort", "pager", "group_by", "filter.fields", "export.fields", "export.add_all", "window", "account", "hold", "release"}
SHOWS = {"back", "open", "menu", "new", "tab", "row.open"}         # may write by the rules of approval, but only move around
# Doing one of these twice is not the same as doing it once: a second line, a second note, a second confirmation.
ONCE = {"save", "click", "dialog.confirm", "dialog.click", "dialog.choose", "dialog.choose_many", "action-menu", "favorite.save", "favorite.delete", "press",
        "row.click", "line.add", "line.remove", "upload", "chatter.note", "playwright"}
SENTENCE = 8                                                # letters: shorter is no sentence
KEYS = ("Tab", "Shift+Tab", "Enter", "Escape")
NUMBERS = ("first", "last", "times", "number", "total", "rows")
BOOLEAN = {"exists", "enabled", "selected", "open_unique", "current_page", "expect_error", "empty", "confirm", "accepted", "default", "shared", "visible", "readonly", "required", "unique"}
ONE_OF = {"expect.field": {"equals", "contains", "matches", "empty", "shown"}, "expect.visible": {"button", "field", "view"},
          "expect.absent": {"button", "field", "text"}}
TEXT_LISTS = {"expect.rows": ("contains", "absent"), "expect.file": ("contains", "absent", "split", "header"), "expect.columns": ("labels",),
              "expect.choices": ("contains",)}
READS = {"read", "read.count"}                              # their value can be used by a later command as {"ref": id}
SOURCES = ("filter", "group", "export")
IDENT = re.compile(r"[a-zA-Z][a-zA-Z_0-9.]*\Z")
FIELD = re.compile(r"[a-zA-Z][a-zA-Z_0-9]*\Z")
TECHNICAL = ("name", "field", "model", "button")


def check_text_lists(op, args):
    """The checks that take lists of texts need at least one, and only texts in it."""
    keys = TEXT_LISTS[op]
    given = [args[key] for key in keys if args.get(key)]
    if not given and type(args.get("count")) is not int and "rows" not in args and not args.get("filename"):
        raise ValueError(f"{op} needs one of {', '.join(keys)}")
    if any(not isinstance(texts, list) or not all(isinstance(t, str) and t for t in texts) for texts in given):
        raise ValueError(f"{op}: {', '.join(keys)} are lists of texts")


def is_ref(value):
    return isinstance(value, dict) and set(value) == {"ref"}


def is_assertion(op, args):
    return op == "look" or op.startswith("expect.") or (op == "save" and bool(args.get("expect_error")))


def may_write(op, args):
    """Whether a command can change data: everything except reads, pictures and assertions. Navigation counts, because leaving a form can autosave it."""
    return op not in NO_WRITE and not op.startswith("expect.") and not (op == "save" and args.get("expect_error"))


def check_args(op, args):
    """Raise ValueError with what is wrong with the arguments of `op`."""
    if op not in OPS:
        raise ValueError(f"unknown operation {op!r}")
    required, optional = OPS[op]
    if not isinstance(args, dict):
        raise ValueError("args must be an object")
    unknown, missing = sorted(args.keys() - {*required, *optional}), [k for k in required if k not in args]
    if unknown or missing:
        raise ValueError(f"{op}: unknown arguments {unknown}, missing arguments {missing}")
    _check_types(op, args)
    if op == "open" and ("." not in args["action"] or not IDENT.fullmatch(args["action"])):
        raise ValueError("open needs an Odoo action XML ID such as sale.action_quotations")
    if op in {"click", "tab"} and bool(args.get("name")) == bool(args.get("label")):
        raise ValueError(f"{op} needs exactly one of name or label")
    if op in ONE_OF and len(ONE_OF[op] & args.keys()) != 1:
        raise ValueError(f"{op} needs exactly one of {', '.join(sorted(ONE_OF[op]))}")
    if op == "dialog.choose_many" and not (isinstance(args["texts"], list) and args["texts"] and all(isinstance(t, str) and t for t in args["texts"])):
        raise ValueError("dialog.choose_many needs a list of record texts")
    if op == "upload" and not (isinstance(args["file"], str) and os.path.isabs(args["file"])):
        raise ValueError("upload needs the absolute path of the file")
    if op == "expect.count" and (type(args["n"]) is not int or args["n"] < 0):
        raise ValueError("expect.count: n must be a whole number, 0 or more")
    if "domain" in args and not _is_domain(args["domain"]):
        raise ValueError(f'{op}: domain is an Odoo domain such as [["active", "=", false]]')
    if op in TEXT_LISTS:
        check_text_lists(op, args)
    check_new_args(op, args)
    _check_values(op, args)


def _is_domain(value):
    terms = [t for t in value if t not in ("&", "|", "!")] if isinstance(value, list) else []
    return bool(terms) and all(isinstance(t, list) and len(t) == 3 and all(isinstance(part, str) and part for part in t[:2]) for t in terms)


def check_new_args(op, args):
    """Arguments with a closed set of values: keys, sort directions, positions."""
    if op in ("playwright", "expect.playwright"):
        parse(args["code"])
        if len(str(args["why"]).strip()) < 8:
            raise ValueError(f"{op}: why says what the code does, in a sentence")
    if op == "hold" and not (isinstance(args["method"], str) and FIELD.fullmatch(args["method"])):
        raise ValueError("hold: method is the name of the server method the screen calls, such as web_search_read")
    if op == "press" and args["key"] not in KEYS:
        raise ValueError(f"press: key must be one of {', '.join(KEYS)}")
    if op == "account" and not (isinstance(args["profile"], str) and IDENT.fullmatch(args["profile"].replace("-", "_"))):
        raise ValueError("account: profile is the name of a profile of the workspace, never a login or a password")
    if op == "look" and not (isinstance(args["ask"], str) and args["ask"].strip()):
        raise ValueError("look: ask is the question the picture answers")
    if "shown" in args and not is_ref(args["shown"]) and not (isinstance(args["shown"], str) and args["shown"].strip()):
        raise ValueError(f"{op}: shown is the text exactly as the testcase says the screen displays it, in quotes")
    if op == "expect.choices" and args["source"] not in SOURCES:
        raise ValueError(f"expect.choices: source must be one of {', '.join(SOURCES)}")
    if op == "expect.groups" and not (isinstance(args["counts"], dict) and args["counts"] and all(type(n) is int for n in args["counts"].values())):
        raise ValueError('expect.groups: counts is {"<group label>": <records>}')
    if op in {"expect.state", "expect.control"} and len(args.keys() - {"op"}) < 2:
        raise ValueError(f"{op} needs at least one state to compare")
    if op in {"sort", "expect.sorted"} and args.get("direction", "ascending") not in ("ascending", "descending"):
        raise ValueError(f"{op}: direction must be ascending or descending")
    for key in NUMBERS:
        least = 0 if key in ("total", "rows") else 1
        if key in args and not is_ref(args[key]) and (type(args[key]) is not int or args[key] < least):
            raise ValueError(f"{op}: {key} must be a whole number from {least}")


def _check_types(op, args):
    if op == "menu" and not isinstance(args["path"], str):
        raise ValueError("menu: path is one text, the labels separated by /: \"Sales/Orders/Quotations\"")
    if "why" in args and len(str(args["why"]).strip()) < SENTENCE:
        raise ValueError(f"{op}: why says what the code does, in a sentence")
    for key in BOOLEAN & args.keys():
        if type(args[key]) is not bool:
            raise ValueError(f"{op}: {key} must be true or false")
    for key in TECHNICAL:
        if key in args and (not isinstance(args[key], str) or not IDENT.fullmatch(args[key])):
            raise ValueError(f"{op}: {key} must be a technical name such as partner_id, not a label or selector")


def _is_value(value):
    if isinstance(value, list):
        return bool(value) and all(isinstance(tag, str) and tag for tag in value)
    return isinstance(value, (str, int, float, bool)) or (isinstance(value, dict) and set(value) == {"ref"})


def _check_values(op, args):
    if "values" in args:
        values = args["values"]
        if not isinstance(values, dict) or not values or any(not FIELD.fullmatch(k) for k in values):
            raise ValueError(f"{op}: values must be an object of technical field names")
        if op in {"set", "line.set"} and len(values) != 1:
            raise ValueError(f"{op}: one field per command, so a failure points at one field")
        if not all(_is_value(v) for v in values.values()):
            raise ValueError(f"{op}: field values must be text, numbers, true/false, a list of tag names or {{\"ref\": command id}}")
