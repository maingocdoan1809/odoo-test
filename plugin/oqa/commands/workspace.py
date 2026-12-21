"""oqa workspace create | list | check."""
import getpass
import sys
from pathlib import Path

from .. import home, workspace
from ..errors import FAILED, OqaError
from .output import emit, status_line


def add_parser(sub):
    group = sub.add_parser("workspace", help="create, list and check workspaces").add_subparsers(dest="action", required=True)

    create = group.add_parser("create", help="create a workspace (mode ask: flags, mode dashboard: a local web form)")
    create.add_argument("name", nargs="?")
    create.add_argument("--mode", choices=["ask", "dashboard"], default="ask")
    create.add_argument("--url")
    create.add_argument("--db")
    create.add_argument("--login")
    create.add_argument("--password-stdin", action="store_true", help="read the password from stdin")
    create.add_argument("--no-browser", action="store_true", help="dashboard mode: print the URL only")
    create.set_defaults(run=run_create)

    group.add_parser("list", help="list workspaces").set_defaults(run=run_list)

    check = group.add_parser("check", help="log in to every environment of a workspace")
    check.add_argument("name")
    check.set_defaults(run=run_check)

    sitemap = group.add_parser("sitemap", help="build the map of menus and actions the profile can see")
    sitemap.add_argument("name")
    sitemap.add_argument("--env", default="main")
    sitemap.add_argument("--profile", default="admin")
    sitemap.set_defaults(run=run_sitemap)

    source = group.add_parser("source", help="register the Odoo source folder scanned for Python constraints")
    source.add_argument("name")
    source.add_argument("path")
    source.set_defaults(run=run_source)

    bd = group.add_parser("bd", help="register Basic Design folders used as context").add_subparsers(dest="bd_action", required=True)
    add = bd.add_parser("add")
    add.add_argument("name")
    add.add_argument("path")
    add.set_defaults(run=run_bd_add)


def run_create(args):
    home.require()
    if args.mode == "dashboard":
        return create_with_form(args)
    missing = [flag for flag in ("name", "url", "db", "login") if not getattr(args, flag)]
    if missing:
        raise OqaError(f"Missing: {', '.join(missing)}. Run: oqa workspace create NAME --url URL --db DB --login LOGIN")
    if args.password_stdin:
        password = sys.stdin.readline().rstrip("\r\n")
    elif sys.stdin.isatty():
        password = getpass.getpass(f"Password for {args.login}: ")
    else:
        raise OqaError("No terminal to ask for the password. Use --password-stdin, or run the command yourself in a terminal.")
    created = workspace.create(args.name, args.url, args.db, args.login, password)
    emit(args, {"workspace": created["name"], "odoo_version": created["odoo_version"]},
         [f"Workspace {created['name']} created. Login OK, Odoo {created['odoo_version']}."])


def create_with_form(args):
    from ..dashboard.server import serve
    from ..dashboard.workspace_form import WorkspaceForm

    page = serve(lambda token: WorkspaceForm(token, args.name or ""), open_browser=not args.no_browser,
                 announce=lambda url: print(f"Fill in the form: {url}", file=sys.stderr), stop_after_post=True)
    if not page.created:
        raise OqaError("The form was closed before a workspace was created.")
    emit(args, {"workspace": page.created["name"], "odoo_version": page.created["odoo_version"]},
         [f"Workspace {page.created['name']} created. Login OK, Odoo {page.created['odoo_version']}."])


def run_list(args):
    rows = [{"name": name, "envs": list(workspace.load(name)["envs"])} for name in workspace.names()]
    emit(args, rows, [f"{r['name']}  ({', '.join(r['envs'])})" for r in rows] or ["No workspace yet. Run: oqa workspace create NAME"])


def run_check(args):
    rows = workspace.check(args.name)
    emit(args, rows, [status_line(r["ok"], r["name"], r["detail"]) for r in rows])
    return 0 if all(r["ok"] for r in rows) else FAILED


def run_sitemap(args):
    from ..odoo import RpcError
    from ..odoo import sitemap

    try:
        data = workspace.sitemap(args.name, args.env, args.profile)
    except RpcError as error:
        raise OqaError(str(error)) from error
    emit(args, {"actions": len(data["actions"]), "file": str(sitemap.file(args.name, args.env, args.profile))},
         [f"Sitemap of {args.name}/{args.env}/{args.profile}: {len(data['actions'])} actions, Odoo {data['version']}."])


def run_bd_add(args):
    data = workspace.load(args.name)
    folder = Path(args.path).expanduser().resolve()
    if not folder.exists():
        raise OqaError(f"{folder} does not exist.")
    roots = data["bd_roots"] if str(folder) in data["bd_roots"] else [*data["bd_roots"], str(folder)]
    home.write_json(workspace.path(args.name), {**data, "bd_roots": roots})
    emit(args, {"bd_roots": roots}, [f"Basic Design registered for {args.name}: {folder}"])


def run_source(args):
    data = workspace.load(args.name)
    folder = Path(args.path).expanduser().resolve()
    if not folder.is_dir():
        raise OqaError(f"{folder} is not a folder.")
    home.write_json(workspace.path(args.name), {**data, "source_dir": str(folder)})
    emit(args, {"source_dir": str(folder)}, [f"Odoo source of {args.name}: {folder}"])
