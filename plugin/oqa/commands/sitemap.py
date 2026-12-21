"""oqa sitemap find | screen: look up actions and the fields and buttons of a screen. Reads only."""
from .. import workspace
from ..errors import OqaError
from ..odoo import meta, sitemap
from .output import emit


def add_parser(sub):
    group = sub.add_parser("sitemap", help="find actions and describe screens").add_subparsers(dest="action", required=True)
    find = group.add_parser("find", help="actions whose XML ID, name, model or menu contain the words")
    find.add_argument("text")
    screen = group.add_parser("screen", help="fields, buttons and modifiers of an action's views")
    screen.add_argument("xmlid")
    screen.add_argument("--fields", help="comma-separated fields to describe in detail")
    for parser in group.choices.values():
        parser.add_argument("--ws", required=True)
        parser.add_argument("--env", default="main")
        parser.add_argument("--profile", default="admin")
    find.set_defaults(run=run_find)
    screen.set_defaults(run=run_screen)


def run_find(args):
    data = sitemap.load(args.ws, args.env, args.profile)
    if not data:
        raise OqaError(f"No sitemap yet. Build it: oqa workspace sitemap {args.ws} --env {args.env} --profile {args.profile}")
    hits = sitemap.find(data, args.text)
    emit(args, hits, [f"{a['xmlid']} | {a['menu'] or a['name']} | {a['model']}" for a in hits] or ["No action matches."])


def run_screen(args):
    shown = sitemap.screen(workspace.rpc(args.ws, args.env, args.profile), args.ws, args.profile, args.xmlid, env=args.env)
    emit(args, shown, [meta.describe(shown, set((args.fields or "").split(",")) - {""})])
