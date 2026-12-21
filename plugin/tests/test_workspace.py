import io
import json
import threading
import urllib.error
import urllib.parse
import urllib.request

import pytest

from oqa import home, workspace
from oqa.cli import main
from oqa.dashboard.server import serve
from oqa.dashboard.workspace_form import WorkspaceForm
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


def post(url, form):
    request = urllib.request.Request(url, urllib.parse.urlencode(form).encode())
    return urllib.request.urlopen(request, timeout=10)


def test_dashboard_form_creates_the_workspace_and_stops(ready_home, odoo):
    urls = []
    thread = threading.Thread(target=lambda: urls.append(serve(
        lambda token: WorkspaceForm(token), open_browser=False, announce=urls.append, stop_after_post=True)))
    thread.start()
    while not urls:
        thread.join(0.05)
    url = urls[0]
    with pytest.raises(urllib.error.HTTPError) as forbidden:
        urllib.request.urlopen(url.split("?")[0] + "?token=nope", timeout=10)
    assert forbidden.value.code == 403
    assert b"Create workspace" in urllib.request.urlopen(url, timeout=10).read()
    with pytest.raises(urllib.error.HTTPError) as wrong:
        post(url, {"name": "rtd", "url": odoo.url, "db": "demo", "login": "admin", "password": "bad"})
    assert wrong.value.code == 400 and b"refused" in wrong.value.read()
    assert b"created" in post(url, {"name": "rtd", "url": odoo.url, "db": "demo", "login": "admin", "password": "secret"}).read()
    thread.join(10)
    assert not thread.is_alive() and workspace.names() == ["rtd"]
