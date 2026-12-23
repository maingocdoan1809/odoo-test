"""A workspace is one Odoo project: environments (url, db), profiles (login per environment) and a test prefix.

`workspace.json` never holds a password. Passwords live in `<home>/secrets.json`, mode 600.
"""
from . import home
from .errors import OqaError

DEFAULT = {"envs": {"main": {"url": "", "db": ""}}, "profiles": {"admin": {"login": "admin"}},
           "test_prefix": "AUTO_TEST_", "lang": "vi", "bd_roots": [], "source_dir": ""}


def path(name):
    return home.workspace_dir(name) / "workspace.json"


def names():
    base = home.require() / "workspaces"
    return sorted(p.name for p in base.iterdir() if (p / "workspace.json").is_file()) if base.is_dir() else []


def load(name):
    data = home.read_json(path(name))
    if not data:
        raise OqaError(f"Workspace {name} does not exist. Create it: oqa workspace create {name}")
    return {**DEFAULT, **data, "name": name}


def verify_login(url, db, login, password):
    """Log in once. Returns the Odoo version, or raises OqaError with what Odoo said."""
    from .odoo import RpcError
    from .odoo.rpc import Odoo

    try:
        return Odoo(url, db).login(login, password).major
    except RpcError as error:
        raise OqaError(str(error)) from error


def create(name, url, db, login, password, env="main", profile="admin"):
    """Check the login, then write a new workspace and save its password. Never overwrites an existing one."""
    home.valid_name(name)
    if path(name).is_file():
        raise OqaError(f"Workspace {name} already exists. Choose another name.")
    if not (url and db and login and password):
        raise OqaError("A workspace needs a URL, a database, a login and a password.")
    version = verify_login(url, db, login, password)
    data = {**DEFAULT, "name": name, "envs": {env: {"url": url.rstrip("/"), "db": db}},
            "profiles": {profile: {"login": login}}}
    home.write_json(path(name), data)
    set_secret(secret_key(name, env, profile), password)
    return {**data, "odoo_version": version}


def update(name, url="", db="", login="", password="", env="main", profile="admin"):
    """Change a workspace: URL and database of an environment, login and password of a profile, or add a profile.

    Empty values keep what is saved. The login is checked first, so a wrong value changes nothing."""
    data = load(name)
    home.valid_name(profile)
    target = env_of(data, env)
    url, db = (url or target["url"]).rstrip("/"), db or target["db"]
    login = login or (data["profiles"].get(profile) or {}).get("login", "")
    password = password or (home.read_json(_secrets(), {}) or {}).get(secret_key(name, env, profile), "")
    if not (login and password):
        raise OqaError(f"Profile {profile} needs a login and a password.")
    version = verify_login(url, db, login, password)
    stored = home.read_json(path(name))
    stored["envs"] = {**stored["envs"], env: {"url": url, "db": db}}
    stored["profiles"] = {**stored["profiles"], profile: {**stored["profiles"].get(profile, {}), "login": login}}
    home.write_json(path(name), stored)
    set_secret(secret_key(name, env, profile), password)
    return {**stored, "name": name, "odoo_version": version}


def remove_profile(name, profile):
    """Forget a login and its passwords. The first account and one a session was opened with stay."""
    data = load(name)
    if profile not in data["profiles"]:
        raise OqaError(f"Workspace {name} has no profile {profile!r}.")
    if profile == "admin" or len(data["profiles"]) == 1:
        raise OqaError(f"Profile {profile} is the main account of {name}: change it instead of removing it.")
    used = [p.parent.name for p in (home.workspace_dir(name) / "sessions").glob("*/session.json") if (home.read_json(p) or {}).get("profile") == profile]
    if used:
        raise OqaError(f"Profile {profile} is used by session {used[0]}, so it cannot be removed.")
    stored = home.read_json(path(name))
    del stored["profiles"][profile]
    home.write_json(path(name), stored)
    gone = {secret_key(name, env, profile) for env in data["envs"]}
    home.write_json(_secrets(), {k: v for k, v in (home.read_json(_secrets(), {}) or {}).items() if k not in gone}, private=True)


def env_of(data, name="main"):
    """{name, url, db} of one environment of a loaded workspace."""
    target = (data.get("envs") or {}).get(name)
    if not target or not target.get("url"):
        raise OqaError(f"Workspace {data['name']} has no environment {name!r}. It has: {', '.join(data.get('envs') or {}) or 'none'}.")
    return {"name": name, "url": target["url"].rstrip("/"), "db": target.get("db", "")}


env = env_of


def secret_key(name, env, profile):
    return f"{name}/{env}/{profile}"


def _secrets():
    return home.require() / "secrets.json"


def set_secret(key, value):
    secrets = home.read_json(_secrets(), {}) or {}
    secrets[key] = value
    home.write_json(_secrets(), secrets, private=True)


def credentials(data, env, profile):
    """(login, password) of a profile. A missing password stops: never borrow another account's."""
    entry = (data["profiles"] or {}).get(profile)
    if not entry:
        raise OqaError(f"Workspace {data['name']} has no profile {profile!r}.")
    password = (home.read_json(_secrets(), {}) or {}).get(secret_key(data["name"], env, profile))
    if password is None:
        raise OqaError(f"No password saved for {profile} on {env} of {data['name']}.")
    return entry["login"], password


def check(name):
    """Log in to every environment and profile. Returns one dict per login: ok, detail."""
    from .odoo import RpcError
    from .odoo.rpc import Odoo

    data, rows = load(name), []
    for env, target in data["envs"].items():
        for profile in data["profiles"]:
            label = f"{env}/{profile}"
            try:
                login, password = credentials(data, env, profile)
                session = Odoo(target["url"], target["db"]).login(login, password)
                rows.append({"name": label, "ok": True, "detail": f"Odoo {session.major}, database {target['db']}"})
            except (RpcError, OqaError) as error:
                rows.append({"name": label, "ok": False, "detail": str(error)})
    return rows


def sitemap(name, env="main", profile="admin"):
    """Log in as the profile and build the workspace's sitemap."""
    from .odoo import sitemap as build

    return build.build(rpc(name, env, profile), name, env, profile)


def database_uuid(name, env="main", profile="admin") -> str:
    """The identity of the database behind the address, or '' when Odoo does not tell this account."""
    from .odoo import RpcError

    try:
        rows = rpc(name, env, profile).search_read("ir.config_parameter", [["key", "=", "database.uuid"]], ["value"])
    except RpcError as error:
        raise OqaError(str(error)) from error
    return rows[0]["value"] if rows else ""


def set_shell(name, python, odoo_bin, conf, pythonpath=""):
    """Remember how to start `odoo shell` for this workspace. Only paths are kept: the password of the database stays in the Odoo config."""
    stored = home.read_json(path(name))
    if not stored:
        raise OqaError(f"Workspace {name} does not exist. Create it: oqa workspace create {name}")
    before = stored.get("odoo_shell")
    home.write_json(path(name), {**stored, "odoo_shell": {"python": python, "odoo_bin": odoo_bin, "conf": conf, "pythonpath": pythonpath}})
    return before


def rpc(name, env="main", profile="admin"):
    """A logged-in Odoo RPC client for a profile of a workspace."""
    from .odoo.rpc import Odoo

    data = load(name)
    target = env_of(data, env)
    login, password = credentials(data, env, profile)
    return Odoo(target["url"], target["db"]).login(login, password)
