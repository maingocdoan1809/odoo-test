"""Workspace = one Odoo project: environments (url, db), profiles (login per environment), PgAdmin, test prefix.
Passwords live in <home>/secrets.json (mode 600), never in workspace.json."""
import os
import re

from . import OqaError, paths

_WS_NAME = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]*$")

DEFAULT = {"name": "", "envs": {"main": {"url": "", "db": ""}}, "profiles": {"admin": {"login": "admin"}},
           "test_prefix": "AUTO_TEST_", "workers": 2, "lang": "vi", "pgadmin": {},
           "bd_roots": [], "bd_ignore": ["*bk*", "*backup*", "archive", "old", "~$*"],
           "bd_version_priority": ["Maintenance", "VersionUp", "Phase3", "Phase2", "Phase1"],
           "source_dir": ""}


def path(ws):
    return paths.ws_dir(ws) / "workspace.json"


def load(ws):
    data = paths.read_json(path(ws))
    if not data:
        raise OqaError(f"Workspace {ws} does not exist. Create it: oqa ws add {ws} --url URL --db DB --login LOGIN, or on the dashboard.")
    return {**DEFAULT, **data, "name": ws}


def valid_name(ws):
    return isinstance(ws, str) and bool(_WS_NAME.match(ws))


def save(ws, data):
    if not valid_name(ws):
        raise OqaError("Tên workspace chỉ gồm chữ cái, số, dấu chấm, gạch ngang, gạch dưới và không bắt đầu bằng dấu chấm.")
    data = {**DEFAULT, **data, "name": ws}
    paths.write_json(path(ws), data)
    return data


def names():
    root = paths.home() / "workspaces"
    return sorted(p.name for p in root.iterdir() if (p / "workspace.json").is_file()) if root.is_dir() else []


def env(ws_data, name="main"):
    envs = ws_data.get("envs") or {}
    if name not in envs:
        raise OqaError(f"Workspace {ws_data['name']} has no environment {name!r}. It has: {', '.join(envs) or 'none'}.")
    e = envs[name]
    if not e.get("url"):
        raise OqaError(f"Environment {name} of {ws_data['name']} has no URL.")
    return {"name": name, "url": e["url"].rstrip("/"), "db": e.get("db", "")}


def _secrets_file():
    return paths.home() / "secrets.json"


def secret_key(ws, env_name, profile):
    return f"{ws}/{env_name}/{profile}"


def get_secret(key):
    return (paths.read_json(_secrets_file(), {}) or {}).get(key)


def secret_keys(ws):
    """Sub-keys ('env/profile' or 'env/pgadmin') that already have a non-empty secret saved for this workspace."""
    prefix = f"{ws}/"
    data = paths.read_json(_secrets_file(), {}) or {}
    return sorted(k[len(prefix):] for k, v in data.items() if k.startswith(prefix) and v not in (None, ""))


def set_secret(key, value):
    data = paths.read_json(_secrets_file(), {}) or {}
    data[key] = value
    paths.write_json(_secrets_file(), data)
    try:
        os.chmod(_secrets_file(), 0o600)
    except OSError:
        pass


def credentials(ws_data, env_name, profile):
    """(login, password) of a profile on an environment. A missing password stops: never borrow another account's."""
    prof = (ws_data.get("profiles") or {}).get(profile)
    if not prof:
        raise OqaError(f"Workspace {ws_data['name']} has no profile {profile!r}.")
    login = (prof.get("logins") or {}).get(env_name) or prof.get("login")
    password = get_secret(secret_key(ws_data["name"], env_name, profile))
    if password is None:
        raise OqaError(f"No password saved for profile {profile} on {env_name} of {ws_data['name']}: "
                       f"oqa ws password {ws_data['name']} --env {env_name} --profile {profile}")
    return login, password
