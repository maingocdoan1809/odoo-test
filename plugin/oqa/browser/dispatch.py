"""Execute one validated operation on the signed-in page and answer with an envelope: exit 0 ok, 1 assertion failed, 2 tool error."""
from contextlib import nullcontext
from datetime import date
from functools import partial
import json

from ..errors import OqaError
from ..recipe import moments
from ..recipe.calls import call_for
from ..ui.screen_map import screen_map
from ..recipe.ops import ONCE, may_write
from ..ui import vocab
from ..ui.errors import ANSWER_S, Blocked, ExpectFailed, ToolError


BRIEF = {"expect.text", "expect.tooltip", "shot"}                 # look at once: a message goes away by itself


def _json_value(value):
    if hasattr(value, "__fspath__"):
        return str(value)
    if value is None or isinstance(value, (int, float, bool, str, dict, list, tuple)):
        return value
    return None


def command_name(command, args):
    """`row` with op `open` is the operation `row.open`."""
    leaf = args.get("op")
    return f"{command}.{leaf}" if command in {"row", "line", "dialog", "expect", "chatter", "label", "filter", "favorite", "export", "read"} and isinstance(leaf, str) else command


class Dispatcher:
    """One dispatcher per signed-in page, executed on its owning browser thread."""

    def __init__(self, o):
        from ..ui.snapshot import Snapshot

        self.o = o
        self.snapshot = Snapshot(o)
        self._step = getattr(o, "steps_before", 0) + len(self.o.log["steps"])

    def _state(self):
        o = self.o
        location = o.where()
        return {"location": location, "view_modes": o.action_view_modes, "default_view": o.default_view,
                "can_open": o.list._kanban_can_open() if location.get("view") == "kanban" else None,
                "facets": o.list.facets()}

    def _controls(self, field):
        """Every control of one x2many table on the form, with the ref to click it and which operation fits."""
        from ..ui.line_controls import hint, table_info

        widget = self.o.form.lines._field(field)
        info = table_info(widget)
        found = [c for c in self.snapshot.take(100)["controls"] if c.get("field") == field and c.get("name") != field]   # not the widget itself
        return {"field": field, **info, "controls": [{**c, "hint": hint(c, field)} for c in found]}

    def _invoke(self, name, args):
        if name == "expect.rpc":                              # a condition on dates is written relative to the day of the run
            args = {**args, "domain": moments.resolve(args["domain"], date.today())}
        path, positional, keyword = call_for(name, args)
        if name in ("filter", "group"):                       # a command sent twice must not switch it off again
            keyword.setdefault("enabled", True)
        if name == "menu" and "model" in keyword:
            self.o.menu(*positional)
            if self.o.where().get("model") != keyword["model"]:
                from playwright.sync_api import TimeoutError as BrowserTimeout
                from ..ui.location import WHERE_JS
                try:
                    self.o.page.wait_for_function("model => (" + WHERE_JS + ")().model === model",
                                                  arg=keyword["model"], timeout=4000)
                except BrowserTimeout as exc:
                    raise ToolError("Wrong destination model after menu navigation") from exc
                if self.o.where().get("model") != keyword["model"]:
                    raise ToolError("Wrong destination model after menu navigation")
            return None
        if name in {"set", "save"} and hasattr(type(self.o.list), "_inline_rows"):
            if self.o.list._inline_rows() and self.o.scope() is self.o.page:
                if name == "set":
                    return self.o.list.inline_set(**keyword)
                if args.get("expect_error"):
                    raise ToolError("Inline refusal needs its own UI assertion")
                return self.o.list.inline_save()
        chain = path.split(".")
        method = self.o
        for part in chain[1:]:
            method = getattr(method, part)
        if name == "set":
            # Validate all widgets before changing the first one. Values still
            # use Odoo's native onchange and field-specific controls.
            for field in keyword:
                self.o.form.widget(field)
        return method(*positional, **keyword)

    def execute(self, request):
        """Run one command. `picture` is the one that outlines what it clicked or compared, None when it has none."""
        self.o.picture = None
        reply = self._execute(request)
        return {**reply, "picture": (self.o.picture or {}).get("path")}

    def _compare(self, run):
        """A failed check counts only on a screen that has finished loading: a slow Odoo still shows the old value."""
        try:
            return run()
        except ExpectFailed:
            if self.o.quiet():
                raise
            self.o.settle(ANSWER_S)
            return run()

    def _execute(self, request):
        from playwright.sync_api import Error as BrowserError
        from ..ui.snapshot import StaleRef

        o = self.o
        command = request.get("command")
        args = request.get("args", {})
        evidence, expected, actual = [], None, None
        wrote = False
        o.sent = False                                              # the library sets it at the click that cannot be taken back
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
                elif command == "map":
                    value = screen_map(self.o.page)
                elif command == "controls":
                    value = self._controls(args["field"])
                elif name == "read":
                    from ..ui.errors import norm
                    field = args["field"]
                    value = norm(self.o.form.read(field, self.o.form.widget(field, for_read=True)))
                else:
                    excluded = {"_record"}
                    if command == "open":
                        excluded |= {"workspace", "ws", "env", "profile", "headed"}
                    arguments = {key: value for key, value in args.items() if key not in excluded}
                    ref = arguments.get("ref") if name == "click" else None
                    if ref is not None:
                        if set(arguments) != {"ref"} or not isinstance(ref, str):
                            raise ValueError("click ref must be a single reference")
                        run = partial(self.snapshot.click, ref)
                    else:
                        call_for(name, arguments)
                        run = partial(self._invoke, name, arguments)
                    if name not in BRIEF:
                        o.settle(ANSWER_S)
                    wrote = may_write(name, arguments)
                    if name.startswith("expect.") or (name == "save" and arguments.get("expect_error")):
                        expected = "save refused" if name == "save" else _expected(name, arguments)
                        self._step += 1
                        with o.step(self._step, name):
                            value = self._compare(run) if name.startswith("expect.") else run()
                            actual = _json_value(value)
                            if actual is None and name in {"expect.text", "expect.visible", "expect.absent"}:
                                actual = {"text": "visible", "visible": "visible", "absent": "absent"}[name.split(".")[1]]
                    else:
                        value = run()
                        if name == "shot" and value:
                            evidence.append(str(value))
                snapshot = value if command in ("snapshot", "state") else self._state()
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
            elif wrote and (isinstance(exc, BrowserError) or name in ONCE and o.sent is True):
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
    if name in {"expect.rows", "expect.file"}:
        return {k: args[k] for k in ("contains", "absent", "count", "split", "header", "rows", "filename") if k in args}
    if name == "expect.record":
        return "present" if args.get("exists", True) else "absent"
    if name == "expect.playwright":
        return args["why"]
    if name == "expect.tooltip":
        return args["contains"]
    if name.split(".")[1] in {"columns", "sorted", "choices", "state", "control", "page", "groups", "rpc"}:
        return {k: v for k, v in args.items() if k != "op"}
    return next((args[k] for k in ("equals", "shown", "n", "text", "contains", "matches", "empty") if k in args), None)
