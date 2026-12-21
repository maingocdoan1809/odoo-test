"""Validated Odoo interaction commands and the Windows-friendly thin entry point."""

import argparse
from contextlib import nullcontext
import json
from pathlib import Path
import re
import sys
from functools import partial

from . import OqaError
from .ui import vocab
from .ui.errors import Blocked, ExpectFailed, ToolError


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


def _json_value(value):
    if hasattr(value, "__fspath__"):
        return str(value)
    if value is None or isinstance(value, (int, float, bool, str, dict, list, tuple)):
        return value
    return None


class Dispatcher:
    """One dispatcher per signed-in page, executed on its owning browser thread."""

    def __init__(self, o, data):
        from .ui.snapshot import Snapshot

        self.o, self.data = o, data
        self.snapshot = Snapshot(o)
        self._recording = None
        self._step = len(self.o.log["steps"])

    def _state(self):
        o = self.o
        location = o.where()
        return {"location": location, "view_modes": o.action_view_modes, "default_view": o.default_view,
                "can_open": o.list._kanban_can_open() if location.get("view") == "kanban" else None,
                "facets": o.list.facets()}

    def _record(self, args):
        from .cli_compiler import Recording

        op = args.get("op")
        if op == "start":
            if self._recording is not None:
                raise ValueError("This session is already recording")
            self._recording = Recording(self.o.evidence_dir.parent,
                                        {"case": self.o.case, "profile": getattr(self.o, "profile", "admin"), **args})
            return self._recording.status()
        if op not in {"stop", "status"}:
            raise ValueError("Use record start, stop or status")
        if self._recording is None:
            return {"recording": False}
        status = self._recording.status()
        if op == "stop":
            self._recording = None
            status["recording"] = False
        return status

    def _invoke(self, name, args, field_control=None):
        path, positional, keyword = call_for(name, args)
        if field_control is not None:
            if name == "expect.field":
                return self.o.expect_field(*positional, **keyword, widget=field_control)
            if name == "set":
                field, value = next(iter(keyword.items()))
                return self.o.form.set_field(field, value, widget=field_control)
        if name == "menu" and "model" in keyword:
            self.o.menu(*positional)
            if self.o.where().get("model") != keyword["model"]:
                from playwright.sync_api import TimeoutError as BrowserTimeout
                from .ui.location import WHERE_JS
                try:
                    self.o.page.wait_for_function("model => (" + WHERE_JS + ")().model === model",
                                                  arg=keyword["model"], timeout=4000)
                except BrowserTimeout as exc:
                    raise ToolError("Wrong destination model after menu navigation") from exc
                if self.o.where().get("model") != keyword["model"]:
                    raise ToolError("Wrong destination model after menu navigation")
            return None
        if name in {"set", "save"} and not self._recording and hasattr(type(self.o.list), "_inline_rows"):
            if self.o.list._inline_rows() and self.o.scope() is self.o.page:
                if name == "set":
                    return self.o.list.inline_set(**keyword)
                if args.get("expect_error"):
                    raise ToolError("Inline refusal needs its own UI assertion")
                return self.o.list.inline_save()
        chain = path.split(".")
        method = self.o if chain[0] == "o" else self.data
        for part in chain[1:]:
            method = getattr(method, part)
        if name == "set":
            # Validate all widgets before changing the first one. Values still
            # use Odoo's native onchange and field-specific controls.
            for field in keyword:
                self.o.form.widget(field)
        if name == "data.create":
            with self.o.setup(strict=True):
                return method(*positional, **keyword)
        return method(*positional, **keyword)

    def execute(self, request, *, field_control=None):
        from playwright.sync_api import Error as BrowserError
        from .ui.snapshot import StaleRef

        o = self.o
        command = request.get("command")
        args = request.get("args", {})
        evidence, expected, actual = [], None, None
        wrote = False
        first_step = len(o.log["steps"])
        name = command
        context = vocab.using(o.ui_vocab) if hasattr(o, "ui_vocab") else nullcontext()
        try:
            if not isinstance(command, str) or not isinstance(args, dict):
                raise ValueError("A command and JSON arguments are required")
            name = command_name(command, args)
            with context:
                if command == "snapshot":
                    value = self.snapshot.take(args.get("limit", 60)) | self._state()
                elif command == "state":
                    value = self._state()
                elif command == "record":
                    value = self._record(args)
                else:
                    excluded = {"_record"}
                    if command == "open":
                        excluded |= {"workspace", "ws", "env", "profile", "headed"}
                    arguments = {key: value for key, value in args.items() if key not in excluded}
                    ref = arguments.get("ref") if name == "click" else None
                    recorded = arguments
                    if ref is not None:
                        if set(arguments) != {"ref"} or not isinstance(ref, str):
                            raise ValueError("click ref must be a single reference")
                        if self._recording:
                            recorded = self.snapshot.semantic_click(ref)
                        run = partial(self.snapshot.click, ref)
                    else:
                        call_for(name, arguments)
                        run = partial(self._invoke, name, arguments, field_control)
                    event = self._recording.prepare(name, recorded, args.get("_record")) if self._recording else None
                    wrote = write_command(command, args)
                    if name.startswith("expect.") or (name == "save" and arguments.get("expect_error")):
                        expected = "save refused" if name == "save" else _expected(name, arguments)
                        self._step += 1
                        with o.step(self._step, name):
                            value = run()
                            actual = _json_value(value)
                            if actual is None and name in {"expect.text", "expect.visible", "expect.absent"}:
                                actual = {"text": "visible", "visible": "visible", "absent": "absent"}[name.split(".")[1]]
                    else:
                        value = run()
                        if name == "shot" and value:
                            evidence.append(str(value))
                    if event is not None:
                        try:
                            self._recording.append(event, value)
                        except OSError as exc:
                            return envelope(2, "RECORD_FAILED", "TOOL",
                                            f"Odoo action completed, but recording failed: {exc}",
                                            data=_json_value(value), evidence=self._evidence(first_step))
                snapshot = value if command == "snapshot" else self._state()
                evidence.extend(self._evidence(first_step))
                return envelope(0, data=_json_value(value), snapshot=json.dumps(snapshot, ensure_ascii=False),
                                evidence=evidence, expected=expected, actual=actual)
        except ExpectFailed as exc:
            return envelope(1, "ASSERTION_FAILED", "FAIL", str(exc), expected=exc.expected, actual=exc.actual,
                            evidence=self._evidence(first_step))
        except (ToolError, OqaError, ValueError, TypeError, BrowserError) as exc:
            if isinstance(exc, StaleRef):
                code = exc.code
            elif isinstance(exc, Blocked):
                code = "BLOCKED"
            elif isinstance(exc, BrowserError) and wrote:
                code = "WRITE_OUTCOME_UNKNOWN"
            elif isinstance(exc, (ValueError, TypeError)):
                code = "USAGE"
            else:
                code = getattr(exc, "diagnosis", {}).get("code", "TOOL_GAP")
            return envelope(2, code, "TOOL", str(exc), evidence=self._evidence(first_step))

    def _evidence(self, start):
        return [item["path"] for step in self.o.log["steps"][start:]
                for item in step.get("evidence", []) if item.get("path")]


def envelope(exit_code, code=None, error_class=None, message=None, **payload):
    return {"ok": exit_code == 0, "exit_code": exit_code, "code": code, "error_class": error_class,
            "message": message, "data": None, "snapshot": None, "evidence": [], "expected": None, "actual": None, **payload}


def _expected(name, args):
    if name in {"expect.absent", "expect.visible"}:
        return name.split(".")[1]
    if name == "expect.rows":
        return {k: args[k] for k in ("contains", "absent") if k in args}
    return next((args[k] for k in ("equals", "n", "text", "contains", "matches", "empty") if k in args), None)


class _Parser(argparse.ArgumentParser):
    def error(self, message):
        raise ValueError(message)


def recognizes(argv):
    if not argv:
        return False
    return argv[0] in VERBS or argv[0] in {"-s", "--session"}


def _parse(argv):
    parser = _Parser(prog="oqa")
    parser.add_argument("command", choices=sorted(VERBS))
    parser.add_argument("values", nargs="*")
    parser.add_argument("-s", "--session", default="default")
    parser.add_argument("--json", metavar="JSON", help="Arguments as JSON object or - for stdin")
    parser.add_argument("--timeout", type=float, default=30)
    for name in ("workspace", "env", "profile", "output", "case"):
        parser.add_argument("--" + name)
    for name in ("headed", "expect-error", "current-page"):
        parser.add_argument("--" + name, action="store_true")
    a = parser.parse_intermixed_args(argv)
    args = json.loads(sys.stdin.read() if a.json == "-" else a.json) if a.json is not None else {}
    if not isinstance(args, dict):
        raise ValueError("--json must contain an object")
    values = a.values
    if a.command in NESTED and values:
        args.setdefault("op", values[0])
        values = values[1:]
    name = command_name(a.command, args)
    if a.command == "compile":
        keys = ("file",)
    elif name == "click":
        keys = ("ref" if values and values[0].startswith("@") else "label",)
    elif name in {"tab", "back", "expect.visible", "expect.absent"}:
        keys = ({"expect.visible": "view", "expect.absent": "text"}.get(name, "label"),)
    else:
        keys = CALLS.get(name, (None, (), ()))[1]
    if len(values) > len(keys):
        raise ValueError("Use --json for named or structured arguments")
    for key, value in zip(keys, values):
        if key in args:
            raise ValueError(f"{key} was provided twice")
        args[key] = int(value) if key == "n" else value
    for k in ("workspace", "env", "profile", "output", "case", "headed", "expect_error", "current_page"):
        if getattr(a, k):
            args.setdefault(k, getattr(a, k))
    return {"session": a.session, "command": a.command, "args": args,
            "write": write_command(a.command, args), "timeout_s": a.timeout}


def main(argv):
    try:
        request = _parse(argv)
        if request["command"] == "compile":
            from .cli_compiler import compile_file

            result = envelope(0, data=compile_file(request["args"]))
        else:
            from .daemon.client import execute

            result = execute(request)
    except (OSError, ValueError, TypeError, ImportError) as exc:
        result = envelope(2, "USAGE", "TOOL", str(exc))
    print(json.dumps(result, ensure_ascii=False))
    return result["exit_code"]
