"""Validate the entire approved recipe before the first UI interaction."""
from copy import deepcopy
import json
import re

from ..cli_commands import call_for

OUTPUT = {"autosave": "record", "save": "record", "read": "text"}
READ = {"read", "expect.field", "expect.text", "expect.visible", "expect.absent", "expect.count"}
OPS = READ | {"open", "menu", "new", "set", "line.new", "line.input", "autosave", "save", "click", "search"}
KEY = re.compile(r"[A-Za-z][A-Za-z0-9_-]{0,79}$")


def resolve(value, outputs):
    if isinstance(value, dict):
        if "ref" in value:
            if set(value) != {"ref"} or value["ref"] not in outputs:
                raise ValueError("Unknown or forward output reference")
            return outputs[value["ref"]]
        return {k: resolve(v, outputs) for k, v in value.items()}
    if isinstance(value, list):
        return [resolve(v, outputs) for v in value]
    return value


def arguments(op, args):
    if not isinstance(args, dict) or "op" in args:
        raise ValueError("Invalid arguments")
    if op == "autosave":
        if args:
            raise ValueError("Autosave takes no arguments")
    elif op in {"line.new", "line.input"}:
        keys = {"field", "control"} if op == "line.new" else {"field", "line", "values"}
        if set(args) != keys or not isinstance(args["field"], str) or not KEY.fullmatch(args["field"]):
            raise ValueError("Invalid embedded line")
        if op == "line.new" and not args["control"]:
            raise ValueError("Specify the approved add-line control")
        if op == "line.input":
            call_for("set", {"values": args["values"]})
            if len(args["values"]) != 1:
                raise ValueError("Only one line field per command")
    elif op == "read":
        if set(args) != {"field"} or not isinstance(args["field"], str) or not KEY.fullmatch(args["field"]):
            raise ValueError("Invalid read field")
    else:
        call_for(op, args)
    if op == "set" and len(args["values"]) != 1:
        raise ValueError("Separate field effects")
    if op == "click" and (set(args) != {"name"} or not args["name"]):
        raise ValueError("Use one technical action")
    if op == "expect.field" and len(args) != 2:
        raise ValueError("One assertion per command")
    for key, value in args.items():
        if key == "values":
            if not value or any(type(v) not in (str, int, float, bool) for v in value.values()):
                raise ValueError("Use typed scalar field values")
        elif key == "n":
            if type(value) is not int:
                raise ValueError("Integer count required")
        elif key in ("empty", "expect_error", "open_unique", "current_page"):
            if type(value) is not bool:
                raise ValueError("Boolean required")
        elif key in ("equals", "value"):
            if type(value) not in (str, int, float, bool):
                raise ValueError("Invalid scalar")
        elif not isinstance(value, str):
            raise ValueError("Text required")


def validate(commands, expected):
    """expected is the separately approved map of source point to [operation, args]."""
    json.dumps([commands, expected], allow_nan=False)
    if not isinstance(commands, list) or not commands or not isinstance(expected, dict) or not expected:
        raise ValueError("Missing commands or approved UI expectations")
    outputs, seen, points = {}, set(), set()
    step = 0
    for c in commands:
        if not isinstance(c, dict) or c.keys() - {"id", "step", "op", "args", "target", "locator", "point", "record"}:
            raise ValueError("Invalid command schema")
        name, op = c.get("id"), c.get("op")
        if not isinstance(name, str) or not KEY.fullmatch(name) or name in seen or op not in OPS:
            raise ValueError("Duplicate ID or unsupported operation")
        seen.add(name)
        if type(c.get("step")) is not int or c["step"] < max(1, step) or c["step"] > step + 1:
            raise ValueError("Steps must start at one and stay contiguous")
        step = c["step"]
        if not isinstance(c.get("target"), dict) or not c["target"].get("model"):
            raise ValueError("Missing approved target")
        target = c["target"]
        if not isinstance(target["model"], str) or not re.fullmatch("[a-zA-Z_][a-zA-Z0-9_.]*", target["model"]):
            raise ValueError("Invalid target model")
        if "id" in target and (type(target["id"]) is not int or target["id"] <= 0 or "record" in c):
            raise ValueError("Invalid or ambiguous record identity")
        if "locator" in c and (not isinstance(c["locator"], str) or not 0 < len(c["locator"]) <= 128):
            raise ValueError("Invalid locator")
        if "record" in c and outputs.get(c["record"]) != "record":
            raise ValueError("Expected an earlier record output")
        args = resolve(c.get("args", {}), {k: "sample" for k, t in outputs.items() if t == "text"})
        arguments(op, args)
        if op in {"line.new", "line.input"}:
            if target.get("view") != "form":
                raise ValueError("Line requires the parent form")
            if op == "line.input" and not any(
                    prev["id"] == args["line"] and prev["op"] == "line.new" and prev["target"] == target
                    and prev.get("record") == c.get("record") and prev["args"]["field"] == args["field"]
                    for prev in commands[:len(seen)-1]):
                raise ValueError("Line command must refer to the same parent and table")
        if op in {"save", "autosave", "set", "click", "line.new", "line.input"}:
            if target.get("view") not in {"form", "list"} or not (
                    target.get("id") or c.get("record") or target.get("draft") in seen - {name}):
                raise ValueError("Bind the write to a record or a preceding New command")
            if "draft" in target and (target.get("id") or c.get("record") or not any(
                    x["id"] == target["draft"] and x["op"] == "new" and x["target"]["model"] == target["model"]
                    for x in commands[:len(seen)-1])):
                raise ValueError("Invalid draft reference")
        if op in {"save", "autosave"} and (not args.get("expect_error") or target.get("marker")):
            marker = target.get("marker")
            existing_form = target.get("view") == "form" and bool(target.get("id") or c.get("record")) and "draft" not in target
            post_ok = (isinstance(target.get("post"), dict) and bool(target["post"])
                       and all(KEY.fullmatch(k) and isinstance(v, str) and v for k, v in target["post"].items())
                       and bool(target.get("action_xmlid")))
            if marker is not None or not existing_form:
                marker = marker or {}
                marker_ok = (isinstance(marker, dict) and isinstance(marker.get("field"), str)
                             and KEY.fullmatch(marker["field"]) and marker.get("value") == "{attempt}." + name)
                if not (marker_ok and post_ok):
                    raise ValueError("Save needs a unique attempt.command marker, postconditions and a reopen action")
            elif not post_ok:
                raise ValueError("Save on an existing record needs postconditions and a reopen action")
        if op == "click" and (target.get("action") != args["name"] or target.get("type") not in ("button", "object", "action")):
            raise ValueError("Bind the technical action and button type")
        if op == "menu" and args.get("model", target["model"]) != target["model"]:
            raise ValueError("Menu target differs from approved model")
        if args.get("expect_error") and not target.get("refusal"):
            raise ValueError("A refused save needs the expected UI reason")
        if op.startswith("expect.") or args.get("expect_error"):
            point = c.get("point")
            if not point or point in points or expected.get(point) != [op, c.get("args", {})]:
                raise ValueError("Unapproved or duplicate expectation")
            points.add(point)
        elif "point" in c:
            raise ValueError("Missing UI assertion")
        if op in OUTPUT and not args.get("expect_error"):
            outputs[name] = OUTPUT[op]
    if points != set(expected):
        raise ValueError("Missing approved point")
    return deepcopy(commands)
