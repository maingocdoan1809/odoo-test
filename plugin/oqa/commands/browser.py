"""oqa browser open | do | snapshot | state | shot | close: explore Odoo one operation at a time, in a browser that stays open."""
import json
import sys

from .. import workspace
from ..browser import client
from ..errors import FAILED, OK, USAGE, OqaError
from .output import emit
from ..recipe import calls


def add_parser(sub):
    group = sub.add_parser("browser", help="explore Odoo in a browser kept open in the background").add_subparsers(dest="action", required=True)

    opened = group.add_parser("open", help="sign in to a workspace and keep the browser open")
    opened.add_argument("--ws", required=True)
    opened.add_argument("--env", default="main")
    opened.add_argument("--profile", default="admin")
    opened.add_argument("--headless", action="store_true", help="no browser window (default: a maximized window opens so you can watch)")
    opened.set_defaults(run=run_open)

    do = group.add_parser("do", help="run one operation, with the same name and arguments as a recipe command")
    do.add_argument("op", help="menu, open, set, click, save, expect.field, ...")
    do.add_argument("--args", default="{}", help='JSON arguments, for example \'{"path": "Sales > Quotations"}\' ("-" reads stdin)')
    do.add_argument("--case", default="", help="the case being tested, so an expect.* counts as the check of its step")
    do.add_argument("--step", type=int, help="the step number of --case")
    do.set_defaults(run=run_do)

    for name, handler, extra in (("snapshot", run_snapshot, ()), ("state", run_state, ()), ("close", run_close, ()), ("shot", run_shot, ("--caption",))):
        parser = group.add_parser(name)
        for flag in extra:
            parser.add_argument(flag, default="shot")
        parser.set_defaults(run=handler)
    controls = group.add_parser("controls", help="every control of one embedded list (Add a line, Add new, Delete row, columns, rows)")
    controls.add_argument("--field", required=True, help="technical name of the x2many field, for example related_change_ids")
    controls.set_defaults(run=run_controls)
    mapped = group.add_parser("map", help="layout of the screen: every element with its place, attributes and CSS selector, chart data")
    mapped.set_defaults(run=run_map)
    for parser in group.choices.values():
        parser.add_argument("--name", default="default")


def run_open(args):
    data = workspace.load(args.ws)
    workspace.env(data, args.env)
    info = client.start(args.name, args.ws, args.env, args.profile, not args.headless)
    out = client.directory(args.name)
    emit(args, {"name": args.name, "pid": info["pid"], "commands": str(out / "commands.jsonl")},
         [f"Browser {args.name} is open on {args.ws}/{args.env}/{args.profile} (pid {info['pid']}).",
          f"Every command is logged in {out / 'commands.jsonl'}. Next: oqa browser snapshot --name {args.name}"])


def run_do(args):
    if bool(args.case) != (args.step is not None):
        raise OqaError("--case and --step go together")
    raw = sys.stdin.read() if args.args == "-" else args.args
    try:
        arguments = json.loads(raw)
    except ValueError as error:
        raise OqaError(f"--args is not valid JSON: {error}") from error
    verb, _, leaf = args.op.partition(".")
    if not isinstance(arguments, dict) or args.op not in calls.CALLS and args.op not in ("read",):
        raise OqaError(f"Unknown operation {args.op!r}. Operations: {', '.join(sorted(calls.CALLS))}, read")
    sent = {**arguments, "op": leaf} if leaf else arguments
    reply = client.call(args.name, "do", {"command": verb, "args": sent, "op": args.op, "meta": {"case": args.case, "step": args.step, "command": args.op, "by": "agent"}}, timeout=180)
    lines = [f"{'ok' if reply['ok'] else 'FAILED'}  {args.op}" + (f"  {reply['message']}" if reply["message"] else "")]
    if reply["data"] is not None:
        lines.append(f"output: {json.dumps(reply['data'], ensure_ascii=False)}")
    if reply["actual"] is not None:
        lines.append(f"actual: {json.dumps(reply['actual'], ensure_ascii=False)}")
    lines += [f"evidence: {path}" for path in reply["evidence"]]
    emit(args, reply, lines)
    return OK if reply["ok"] else (FAILED if reply["exit_code"] == 1 else USAGE)


def _simple(args, command, params=None):
    reply = client.call(args.name, "do", {"command": command, "args": params or {}, "meta": {"case": "", "command": command}})
    emit(args, reply, [json.dumps(reply["data"], ensure_ascii=False, indent=2)] if reply["ok"] else [f"FAILED  {reply['message']}"])
    return 0 if reply["ok"] else 2


def run_snapshot(args):
    return _simple(args, "snapshot", {"limit": 60})


def run_state(args):
    return _simple(args, "state")


def run_shot(args):
    return _simple(args, "shot", {"caption": args.caption})


def run_map(args):
    reply = client.call(args.name, "do", {"command": "map", "args": {}, "meta": {"case": "", "command": "map"}})
    if not reply["ok"]:
        emit(args, reply, [f"FAILED  {reply['message']}"])
        return 2
    emit(args, reply, [json.dumps(item, ensure_ascii=False) for item in reply["data"]])
    return OK


def run_close(args):
    try:
        client.call(args.name, "close")
    except OqaError:
        pass
    emit(args, {"closed": args.name}, [f"Browser {args.name} closed."])



def run_controls(args):
    reply = client.call(args.name, "do", {"command": "controls", "args": {"field": args.field}, "meta": {"case": "", "command": "controls"}})
    if not reply["ok"]:
        emit(args, reply, [f"FAILED  {reply['message']}"])
        return 2
    data = reply["data"]
    lines = [f"{data['field']}: {data['kind']}, {data['rows']} row(s){', read-only' if data['readonly'] else ''}"
             f"{', optional columns toggle' if data['optional_columns'] else ''}",
             "columns: " + (", ".join(c["name"] for c in data["columns"]) or "none visible")]
    lines += [f"  {c['ref']}  {c.get('role', ''):<7} {c.get('name') or '-':<22} {(c.get('label') or '')[:60]}" + (f"\n      -> {c['hint']}" if c["hint"] else "")
              for c in data["controls"]]
    emit(args, data, lines)
