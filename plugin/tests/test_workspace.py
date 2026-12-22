import io
import json

import pytest

from oqa import home, workspace
from oqa.cli import main
from oqa.errors import OqaError


def create_args(odoo, name="rtd", password="secret"):
    return ["workspace", "create", name, "--url", odoo.url, "--db", odoo.db, "--login", odoo.login, "--password-stdin"], password


def test_create_in_ask_mode_saves_the_workspace_and_keeps_the_password_apart(ready_home, odoo, monkeypatch, capsys):
    argv, password = create_args(odoo)
    monkeypatch.setattr("sys.stdin", io.StringIO(password + "\n"))
    assert main(["--json", *argv]) == 0
    assert json.loads(capsys.readouterr().out) == {"workspace": "rtd", "odoo_version": 17}
    data = home.read_json(ready_home / "workspaces" / "rtd" / "workspace.json")
    assert data["envs"]["main"] == {"url": odoo.url, "db": "demo"}
    assert "secret" not in (ready_home / "workspaces" / "rtd" / "workspace.json").read_text()
    assert home.read_json(ready_home / "secrets.json") == {"rtd/main/admin": "secret"}


def test_a_wrong_password_writes_nothing(ready_home, odoo, monkeypatch, capsys):
    argv, _ = create_args(odoo)
    monkeypatch.setattr("sys.stdin", io.StringIO("wrong\n"))
    assert main(argv) == 2
    assert "refused" in capsys.readouterr().err
    assert workspace.names() == [] and not (ready_home / "secrets.json").exists()


def test_a_second_workspace_with_the_same_name_is_refused(ready_home, odoo):
    workspace.create("rtd", odoo.url, "demo", "admin", "secret")
    with pytest.raises(OqaError, match="already exists"):
        workspace.create("rtd", odoo.url, "demo", "admin", "secret")


def test_list_and_check(ready_home, odoo, capsys):
    workspace.create("rtd", odoo.url, "demo", "admin", "secret")
    assert main(["--json", "workspace", "list"]) == 0
    assert json.loads(capsys.readouterr().out) == [{"name": "rtd", "envs": ["main"]}]
    assert main(["workspace", "check", "rtd"]) == 0
    assert "Odoo 17" in capsys.readouterr().out
    home.write_json(ready_home / "secrets.json", {"rtd/main/admin": "changed"})
    assert main(["workspace", "check", "rtd"]) == 10


def test_missing_flags_say_what_to_run(ready_home, capsys):
    assert main(["workspace", "create", "rtd"]) == 2
    assert "Missing: url, db, login" in capsys.readouterr().err


def test_not_initialised_says_run_init(capsys):
    assert main(["workspace", "list"]) == 3
    assert "oqa init" in capsys.readouterr().err


def test_dashboard_mode_opens_the_dashboard_on_the_create_page_and_returns(ready_home, monkeypatch, capsys):
    opened = []
    monkeypatch.setattr("oqa.dashboard.app.ensure_running", lambda page=None, wait=15: opened.append(page) or "http://127.0.0.1:8787/")
    assert main(["workspace", "create", "--mode", "dashboard"]) == 0
    out = capsys.readouterr().out
    assert opened == ["#/new"] and "http://127.0.0.1:8787/#/new" in out and "oqa workspace check" in out
    assert main(["workspace", "create", "--mode", "dashboard", "--no-browser"]) == 0
    assert opened[-1] is None                                                                          # --no-browser prints the URL only


def test_update_keeps_the_password_and_adds_a_second_profile(ready_home, odoo):
    workspace.create("rtd", odoo.url, odoo.db, odoo.login, "secret")
    workspace.update("rtd", url=odoo.url + "/")
    workspace.update("rtd", login=odoo.login, password="secret", profile="english")
    data = workspace.load("rtd")
    assert data["envs"]["main"]["url"] == odoo.url and set(data["profiles"]) == {"admin", "english"}
    assert home.read_json(ready_home / "secrets.json") == {"rtd/main/admin": "secret", "rtd/main/english": "secret"}


def test_update_with_a_wrong_password_changes_nothing(ready_home, odoo):
    workspace.create("rtd", odoo.url, odoo.db, odoo.login, "secret")
    before = (ready_home / "workspaces" / "rtd" / "workspace.json").read_text()
    with pytest.raises(OqaError, match="refused"):
        workspace.update("rtd", password="wrong")
    with pytest.raises(OqaError, match="needs a login and a password"):
        workspace.update("rtd", login="other", profile="english")
    assert (ready_home / "workspaces" / "rtd" / "workspace.json").read_text() == before
    assert home.read_json(ready_home / "secrets.json") == {"rtd/main/admin": "secret"}


def test_a_profile_is_removed_with_its_password_unless_it_is_main_or_used(ready_home, odoo):
    workspace.create("rtd", odoo.url, odoo.db, odoo.login, "secret")
    workspace.update("rtd", login=odoo.login, password="secret", profile="english")
    with pytest.raises(OqaError, match="main account"):
        workspace.remove_profile("rtd", "admin")
    used = ready_home / "workspaces" / "rtd" / "sessions" / "s-1" / "session.json"
    home.write_json(used, {"profile": "english"})
    with pytest.raises(OqaError, match="used by session s-1"):
        workspace.remove_profile("rtd", "english")
    used.unlink()
    workspace.remove_profile("rtd", "english")
    assert list(workspace.load("rtd")["profiles"]) == ["admin"]
    assert home.read_json(ready_home / "secrets.json") == {"rtd/main/admin": "secret"}
