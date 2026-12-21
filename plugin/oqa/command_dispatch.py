"""Execute validated browser commands and record their results."""
from contextlib import nullcontext
from functools import partial
import json

from . import OqaError
from .command_spec import call_for, command_name, write_command
from .ui import vocab
from .ui.errors import Blocked, ExpectFailed, ToolError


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
