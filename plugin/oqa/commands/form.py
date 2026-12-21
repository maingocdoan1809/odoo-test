"""oqa form plan: dry-run a form with Odoo's own onchange. Reads only, nothing is saved."""
import argparse
import json

from .. import workspace
from ..errors import OqaError
from ..odoo import formplan, sitemap
from ..ui.shadow import action_defaults


class Step(argparse.Action):
    """--set, --add-line and --edit-line share one list, so the steps run in the order they were typed."""

    def __call__(self, parser, namespace, text, option_string=None):
        namespace.steps = [*(getattr(namespace, "steps", None) or []), (option_string, text)]


def add_parser(sub):
    group = sub.add_parser("form", help="dry-run a form with Odoo's own onchange (nothing is saved)").add_subparsers(dest="action", required=True)
    plan = group.add_parser("plan", help="what shows, what is required and what Odoo warns, after the given values")
    plan.add_argument("xmlid")
    plan.add_argument("--ws", required=True)
    plan.add_argument("--env", default="main")
    plan.add_argument("--profile", default="admin")
    plan.add_argument("--record", type=int, help="plan on an existing record id instead of a new one")
    plan.add_argument("--set", dest="steps", action=Step, metavar="FIELD=VALUE")
    plan.add_argument("--add-line", dest="steps", action=Step, metavar="TABLE:COLUMN=VALUE,...")
    plan.add_argument("--edit-line", dest="steps", action=Step, metavar="TABLE:ROW:COLUMN=VALUE,...")
    plan.set_defaults(run=run_plan)

    required = group.add_parser("required", help="the fields the form requires: always, and under which condition, after the given values")
    for flag, kw in (("xmlid", {}), ("--ws", {"required": True}), ("--env", {"default": "main"}), ("--profile", {"default": "admin"})):
        required.add_argument(flag, **kw)
    required.add_argument("--record", type=int)
    required.add_argument("--set", dest="steps", action=Step, metavar="FIELD=VALUE")
    required.set_defaults(run=run_required)


def columns(text):
    pairs = [item.partition("=") for item in text.split(",") if item.strip()]
    if not pairs or any(not sep for _, sep, _ in pairs):
        raise OqaError("Columns are written column=value,column=value.")
    return {name.strip(): value.strip() for name, _, value in pairs}


def form_step(option, text):
    """("--set", "a=v") -> ("a", "v"); ("--add-line", "table:c=v") -> ("+table", {c: v}); ("--edit-line", "table:1:c=v") -> ("~table:1", {...})."""
    if option == "--set":
        name, sep, value = text.partition("=")
        if not sep or not name.strip():
            raise OqaError("--set takes field=value.")
        return name.strip(), value
    table, _, rest = text.partition(":")
    if option == "--add-line":
        return "+" + table.strip(), columns(rest)
    index, _, cols = rest.partition(":")
    if not index.strip().isdigit():
        raise OqaError("--edit-line takes table:row:column=value (row 0 is the first).")
    return f"~{table.strip()}:{index.strip()}", columns(cols)


def run_plan(args):
    print(json.dumps(planned(args), ensure_ascii=False, indent=2))


def planned(args):
    rpc = workspace.rpc(args.ws, args.env, args.profile)
    shown = sitemap.screen(rpc, args.ws, args.profile, args.xmlid, env=args.env)
    view = (shown.get("views") or {}).get("form")
    if not view:
        raise OqaError(f"{args.xmlid} has no form view for this profile.")
    steps = [form_step(option, text) for option, text in getattr(args, "steps", None) or []]
    return formplan.plan(rpc, shown["model"], view, steps, record_id=args.record,
                         context=None if args.record else action_defaults(rpc, args.xmlid))


def run_required(args):
    """Required fields in three groups: always, only under a condition, and what is still missing for the values given."""
    result = planned(args)
    rows = result["requirements"]
    always = [r for r in rows if r["always"]]
    conditional = [r for r in rows if not r["always"]]
    if getattr(args, "json", False):
        print(json.dumps({"model": result["model"], "always": always, "conditional": conditional,
                          "missing_now": result["required_missing"]}, ensure_ascii=False, indent=2))
        return
    print(f"{result['model']}: {len(always)} always required, {len(conditional)} required under a condition")
    print("\nAlways required:")
    print("\n".join(f"  {r['field']:<32} {r['label']}" for r in always) or "  none")
    print("\nRequired when (state shown for the values on the form now):")
    for r in conditional:
        state = "REQUIRED now" if r["required_now"] else "not required now"
        print(f"  {r['field']:<32} {state:<17} {'empty' if r['empty'] else 'filled':<7} {'[hidden] ' if r['hidden_now'] else ''}if {r['expression']}")
    print("\nStill missing before save:", ", ".join(m["field"] for m in result["required_missing"]) or "nothing")
    print("\nServer-side rules (Python constraints, for example Incident needs a classification) are not in the view: see oqa survey ACTION --ws WORKSPACE.")
