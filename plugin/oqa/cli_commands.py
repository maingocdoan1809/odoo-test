"""Validated Odoo interaction commands and the Windows-friendly thin entry point."""

import argparse
import json
import sys

from . import OqaError
from .command_dispatch import Dispatcher as Dispatcher, envelope
from .command_spec import CALLS as CALLS, NESTED, VERBS, call_for as call_for, command_name, write_command as write_command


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
