"""Versioned interaction recordings compiled to the existing OQA script format."""

from collections import defaultdict
import json
import keyword
import math
from pathlib import Path
import re

from .command_spec import call_for


VERSION = 1
_KEY = re.compile(r"[a-zA-Z0-9][a-zA-Z0-9_.-]{0,89}\Z")
_VAR = re.compile(r"[a-zA-Z][a-zA-Z0-9_]{0,63}\Z")
_SETUP = {"data.key", "data.pick", "data.create"}
_FIELDS = {"schema_version", "case", "profile", "step", "point", "setup", "assert", "command", "args", "bind"}


def is_assertion(name, args):
    return name.startswith("expect.") or (name == "save" and args.get("expect_error") is True)


def _has_ref(value):
    if isinstance(value, str):
        return bool(re.fullmatch(r"@[a-f0-9]{32}\.\d+\.\d+", value))
    if isinstance(value, dict):
        return any(_has_ref(element) for element in value.values())
    return isinstance(value, list) and any(_has_ref(element) for element in value)


def _step(value, label):
    if type(value) is int:
        value = {"n": value, "title": ""}
    if (not isinstance(value, dict) or value.keys() - {"n", "title"} or type(value.get("n")) is not int
            or value["n"] <= 0 or not isinstance(value.get("title", ""), str)):
        raise ValueError(f"{label} needs a positive integer n and an optional title")
    return value["n"], value.get("title", "")


def _valid_event(event):
    if not isinstance(event, dict) or event.keys() - _FIELDS or type(event.get("schema_version")) is not int or event["schema_version"] != VERSION:
        raise ValueError("Expected a JSONL event using schema_version 1")
    for name in ("case", "profile"):
        if not isinstance(event.get(name), str) or not _KEY.fullmatch(event[name]):
            raise ValueError(f"Invalid recording {name}")
    name = event.get("command")
    args = event.get("args")
    if not isinstance(name, str) or not isinstance(args, dict) or "ref" in args or _has_ref(args):
        raise ValueError("Replay requires a supported command with semantic arguments")
    if event.get("assert") is not is_assertion(name, args):
        raise ValueError("The assertion flag does not match the command")
    setup = event.get("setup")
    if type(setup) is not bool or (setup and (name not in _SETUP or event.get("step") is not None or event.get("point") is not None)):
        raise ValueError("Setup precedes step 1 and accepts only data fixture commands")
    if not setup:
        _step(event.get("step"), "step")
        if name in {"data.create", "data.pick"}:
            raise ValueError("Record lookup and setup RPC writes belong before the first verified step")
        if event.get("point") is not None:
            _step(event["point"], "point")
    bind = event.get("bind")
    if bind is not None and (name not in _SETUP or not isinstance(bind, str) or not _VAR.fullmatch(bind)
                             or bind in {"o", "data"} or keyword.iskeyword(bind)):
        raise ValueError("Only data fixture commands may bind a valid variable")
    return call_for(name, args)


class Recording:
    def __init__(self, directory, args):
        self.case, self.profile = args.get("case"), args.get("profile", "admin")
        for value in (self.case, self.profile):
            if not isinstance(value, str) or not _KEY.fullmatch(value):
                raise ValueError("record start requires a valid case and profile")
        filename = args.get("file", "steps.jsonl")
        if not isinstance(filename, str) or not _KEY.fullmatch(filename) or not filename.endswith(".jsonl"):
            raise ValueError("Recording name must be a local .jsonl filename")
        self.path = Path(directory) / filename
        self.count = 0
        self.derived = {}
        with self.path.open("x", encoding="utf-8"):
            pass

    def status(self):
        return {"recording": True, "file": str(self.path), "events": self.count}

    def _substitute(self, value):
        if isinstance(value, str) and value in self.derived:
            return {"$var": self.derived[value]}
        if isinstance(value, dict):
            return {key: self._substitute(item) for key, item in value.items()}
        if isinstance(value, list):
            return [self._substitute(item) for item in value]
        return value

    def prepare(self, name, args, meta):
        meta = {} if meta is None else meta
        if not isinstance(meta, dict) or meta.keys() - {"step", "point", "bind", "setup"}:
            raise ValueError("Invalid recording metadata")
        setup = meta.get("setup", name in _SETUP)
        event = {
            "schema_version": VERSION, "case": self.case, "profile": self.profile, "command": name,
            "args": self._substitute(args), "step": meta.get("step", None if setup else 1), "point": meta.get("point"),
            "setup": setup, "assert": is_assertion(name, args),
        }
        if "bind" in meta or name == "data.key":
            event["bind"] = meta.get("bind", f"key_{self.count + 1}")
        _valid_event(event)
        return event

    def append(self, event, value=None):
        with self.path.open("a", encoding="utf-8", newline="\n") as stream:
            stream.write(json.dumps(event, ensure_ascii=False, sort_keys=True, allow_nan=False) + "\n")
        if event.get("bind") and isinstance(value, str):
            self.derived[value] = event["bind"]
        self.count += 1


def _literal(value, names):
    if isinstance(value, dict):
        if set(value) == {"$var"}:
            name = value["$var"]
            if not isinstance(name, str) or name not in names:
                raise ValueError("Undefined replay variable")
            return name
        return "{" + ", ".join(f"{key!r}: {_literal(value[key], names)}" for key in sorted(value)) + "}"
    if isinstance(value, list):
        return "[" + ", ".join(_literal(item, names) for item in value) + "]"
    if value is None or type(value) in {str, bool, int, float}:
        if type(value) is float and not math.isfinite(value):
            raise ValueError("Replay numbers must be finite")
        return repr(value)
    raise ValueError("Unsupported replay value")


def compile_events(events):
    cases = defaultdict(list)
    for line, event in enumerate(events, 1):
        try:
            _valid_event(event)
            cases[event["case"]].append(event)
        except ValueError as exc:
            raise ValueError(f"JSONL line {line}: {exc}") from exc
    if not cases:
        raise ValueError("No commands to compile")
    return {case: _compile_case(case, rows) for case, rows in sorted(cases.items())}


def _compile_case(case, rows):
    profile = rows[0]["profile"]
    lines = [f"# OQA JSONL v1, case {case}, profile {profile}", "def test(o, data):"]
    names = set()
    active_step, active_point = None, None
    steps_with_checks = set()
    steps = set()
    points = set()
    setup = False
    for event in rows:
        if event["profile"] != profile:
            raise ValueError(f"{case}: one native OQA profile is required per case")
        if event["setup"]:
            if active_step is not None:
                raise ValueError(f"{case}: setup must precede the first step")
            if not setup:
                lines.append("    with o.setup(strict=True):")
                setup = True
            indent = 8
        else:
            step = _step(event["step"], "step")
            if step != active_step:
                if active_step is not None and step[0] <= active_step[0]:
                    raise ValueError(f"{case}: steps must be grouped in ascending order")
                lines.append(f"    with o.step({step[0]}, {step[1]!r}):")
                active_step, active_point = step, None
                steps.add(step[0])
                points.clear()
            point = _step(event["point"], "point") if event.get("point") is not None else None
            if point is not None and point != active_point:
                if point[0] in points:
                    raise ValueError(f"{case}: point declarations must be contiguous within a step")
                lines.append(f"        with o.point({point[0]}, {point[1]!r}):")
                points.add(point[0])
            active_point = point
            indent = 12 if point is not None else 8
            if event["assert"]:
                steps_with_checks.add(step[0])
        path, args, kwargs = call_for(event["command"], event["args"])
        values = [_literal(value, names) for value in args]
        # A dictionary expansion also keeps Python's reserved words valid as Odoo field names.
        if kwargs:
            values.append("**" + _literal(kwargs, names))
        assignment = ""
        if bind := event.get("bind"):
            if bind in names:
                raise ValueError(f"{case}: replay variable {bind!r} is already defined")
            assignment = bind + " = "
            names.add(bind)
        lines.append(" " * indent + f"{assignment}{path}({', '.join(values)})")
    if not steps or steps != steps_with_checks:
        raise ValueError(f"{case}: each replay step needs an explicit UI assertion")
    return "\n".join(lines) + "\n"


def compile_file(args):
    source = Path(args.get("file") or "")
    if not source.is_file() or source.stat().st_size > 10_000_000:
        raise ValueError("Select a JSONL recording under 10 MB")
    with source.open(encoding="utf-8-sig") as stream:
        data = compile_events(json.loads(line) for line in stream if line.strip())
    if case := args.get("case"):
        if case not in data:
            raise ValueError("Recording does not contain the requested case")
        data = {case: data[case]}
    if output := args.get("output"):
        target = Path(output)
        if len(data) == 1 and target.suffix == ".py":
            target.write_text(next(iter(data.values())), encoding="utf-8", newline="\n")
        else:
            target.mkdir(parents=True, exist_ok=True)
            for case, script in data.items():
                (target / (case + ".py")).write_text(script, encoding="utf-8", newline="\n")
        return {"cases": sorted(data), "output": str(target)}
    return {"scripts": data}
