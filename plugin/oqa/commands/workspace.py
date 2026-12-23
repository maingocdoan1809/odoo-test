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

    update = group.add_parser("update", help="change the URL, database or a login of a workspace, or add a login profile")
    update.add_argument("name")
    update.add_argument("--url", default="")
    update.add_argument("--db", default="")
    update.add_argument("--login", default="")
    update.add_argument("--env", default="main")
    update.add_argument("--profile", default="admin", help="an existing profile to change, or a new name to add")
    update.add_argument("--password-stdin", action="store_true", help="read a new password from stdin; without it the saved one stays")
    update.set_defaults(run=run_update)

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

    shell = group.add_parser("shell", help="register how to start `odoo shell`, which loads the data of cases (only for an Odoo on this computer)")
    shell.add_argument("name")
    shell.add_argument("--python", help="the Python that runs Odoo")
    shell.add_argument("--odoo-bin", help="odoo-bin, or the odoo script of the source folder")
    shell.add_argument("--conf", help="the Odoo config file of the tested server")
    shell.add_argument("--pythonpath", default="", help="folder with the odoo package, when that Python does not find it by itself")
    shell.add_argument("--clean", action="store_true", help="remove the test data that runs left behind")
    shell.set_defaults(run=run_shell)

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


def run_update(args):
    home.require()
    current = workspace.load(args.name)
    password = sys.stdin.readline().rstrip("\r\n") if args.password_stdin else ""
    if not password and args.profile not in current["profiles"]:
        if not sys.stdin.isatty():
            raise OqaError("A new profile needs a password. Use --password-stdin, or run the command yourself in a terminal.")
        password = getpass.getpass(f"Password for {args.login}: ")
    saved = workspace.update(args.name, args.url, args.db, args.login, password, args.env, args.profile)
    emit(args, {"workspace": saved["name"], "odoo_version": saved["odoo_version"]},
         [f"Workspace {saved['name']} updated. Login OK for {args.profile}, Odoo {saved['odoo_version']}."])


def create_with_form(args):
    """Dashboard mode: open the dashboard on the create-workspace page. The password is typed there and never reaches the chat."""
    from ..dashboard import app

    address = app.ensure_running(None if args.no_browser else "#/new")
    emit(args, {"url": address + "#/new"}, [f"Fill in the workspace form: {address}#/new",
                                            "When it says the workspace is created, check it: oqa workspace check NAME"])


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


def run_shell(args):
    """Register the shell when paths are given, then open it once: the check that it reaches the tested database."""
    from ..run.data.loader import Loader

    before = workspace.load(args.name).get("odoo_shell")
    given = [args.python, args.odoo_bin, args.conf]
    if any(given):
        if not all(given):
            raise OqaError("Give all of --python, --odoo-bin and --conf")
        paths = [str(Path(p).expanduser().absolute()) for p in given]           # not resolved: a venv finds its packages by the path of its link
        missing = [p for p in paths if not Path(p).is_file()]
        if missing:
            raise OqaError(f"Not a file: {', '.join(missing)}")
        workspace.set_shell(args.name, *paths, args.pythonpath)
    loader = Loader(args.name)
    try:
        about = loader.open().about
        swept = loader.sweep() if args.clean else None
    except OqaError:
        if any(given):
            workspace.set_shell(args.name, **(before or dict.fromkeys(("python", "odoo_bin", "conf", "pythonpath"), "")))
        raise
    finally:
        loader.close()
    emit(args, {**about, "swept": swept}, [f"Odoo shell of {args.name} OK: database {about['db']}, today is {about['today']} ({about['tz']})."] +
         ([f"Removed {swept['found'] - len(swept['left'])} test record(s)." + (f" Odoo refused to delete: {', '.join(swept['left'][:10])}" if swept["left"] else "")] if swept else []))


def run_bd_add(args):
    from ..testcase import bd_store
    folder = Path(args.path).expanduser().resolve()
    roots = bd_store.register(args.name, folder)
    emit(args, {"bd_roots": roots}, [f"Basic Design registered for {args.name}: {folder}"])


def run_source(args):
    data = workspace.load(args.name)
    folder = Path(args.path).expanduser().resolve()
    if not folder.is_dir():
        raise OqaError(f"{folder} is not a folder.")
    home.write_json(workspace.path(args.name), {**data, "source_dir": str(folder)})
    emit(args, {"source_dir": str(folder)}, [f"Odoo source of {args.name}: {folder}"])
