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
    rpc = workspace.rpc(args.ws, args.env, args.profile)
    shown = sitemap.screen(rpc, args.ws, args.profile, args.xmlid, env=args.env)
    view = (shown.get("views") or {}).get("form")
    if not view:
        raise OqaError(f"{args.xmlid} has no form view for this profile.")
    steps = [form_step(option, text) for option, text in args.steps or []]
    print(json.dumps(formplan.plan(rpc, shown["model"], view, steps, record_id=args.record,
                                    context=None if args.record else action_defaults(rpc, args.xmlid)), ensure_ascii=False, indent=2))
