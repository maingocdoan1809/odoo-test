"""The room the sessions take: listing it, and deleting only what the user already has or no longer needs."""
import os
import threading

import pytest

from oqa import home, session
from oqa.browser import client
from oqa.cli import main
from oqa.dashboard import inbox, storage
from oqa.errors import OqaError
from tests.dashboard.test_api import dash  # noqa: F401 - fixture
from tests.run.test_run import fake_browser  # noqa: F401 - fixture


@pytest.fixture
def finished(session_id):
    """The folder of a session whose only case passed, with a picture of 5000 bytes."""
    folder = session.find(session_id)
    step = {"n": 1, "action": "a", "expected": "e", "actual": "x", "status": "PASS", "shots": [], "commands": []}
    result = {"id": "TC-SO-01", "title": "t", "status": "PASS", "reason": "", "steps": [step], "ai_judged": [], "paused": None}
    home.write_json(folder / "results" / "TC-SO-01.json", result)
    home.write_json(session.state_file(folder, "TC-SO-01"), {"status": "PASS", "reason": "", "cursor": 1, "steps": {"1": step}, "paused": None})
    (folder / "browser" / "evidence").mkdir(parents=True)
    (folder / "browser" / "evidence" / "a.png").write_bytes(b"x" * 5000)
    return folder


def test_every_session_is_listed_with_its_workspace_and_size(dash, finished):  # noqa: F811
    data = dash.call("/api/storage")[1]
    row = data["sessions"][0]
    assert (row["id"], row["workspace"], row["phase"], row["exported"]) == (finished.name, "rtd", "done", False)
    assert 5000 < row["bytes"] <= data["workspaces"][0]["bytes"] == data["bytes"] and data["workspaces"][0]["sessions"] == 1 and data["free"] > 0


def test_a_finished_session_is_deleted_only_after_its_results_were_downloaded(dash, finished, started):  # noqa: F811
    sid, address = finished.name, f"/api/sessions/{finished.name}"
    status, body = dash.post(address + "/delete")
    assert status == 400 and "not downloaded" in body["error"] and finished.is_dir()
    assert dash.call(address + "/report.xlsx")[0] == 200
    for _ in range(40):                                                                                  # noted after the last byte is sent, so a moment later
        if exported := dash.call("/api/storage")[1]["sessions"][0]["exported"]:
            break
        threading.Event().wait(0.05)
    assert exported
    later = finished / "results" / "TC-SO-01.json"
    os.utime(later, (later.stat().st_mtime + 100,) * 2)                                                  # a case ran again: the file the user has is old
    assert dash.post(address + "/delete")[0] == 400
    os.utime(later, (later.stat().st_mtime - 200,) * 2)
    inbox.create("repair", {"session": sid, "case": "TC-SO-01"})
    status, body = dash.post(address + "/delete")
    assert status == 200 and body["bytes"] > 5000 and not finished.exists()
    assert list((home.root() / "trash").iterdir()) == [] and inbox.take_next() is None                       # nobody is asked to repair it any more
    assert dash.call("/api/storage")[1]["sessions"] == [] and dash.call(address)[0] == 400
    assert (home.workspace_dir("rtd") / "analyses" / started[0] / "analysis.json").is_file()                 # it can be run again


def test_a_running_session_is_never_deleted_and_an_unfinished_one_closes_its_browsers(finished, fake_browser):  # noqa: F811
    session.mark_running(finished)
    with pytest.raises(OqaError, match="is running"):
        storage.delete(finished.name, force=True)
    session.unmark_running(finished)
    home.write_json(session.state_file(finished, "TC-SO-01"), {"status": "PAUSED", "reason": "", "cursor": 1, "steps": {}, "paused": {"case": "TC-SO-01"}})
    fake_browser(f"run-{finished.name}", {})
    info = client.meta(f"run-{finished.name}")
    storage.delete(finished.name)
    assert not finished.exists() and not client.alive(info)


def test_a_session_that_is_open_in_another_program_stays_whole(finished, monkeypatch):
    def refuse(self, target):
        raise PermissionError("in use")
    monkeypatch.setattr(type(finished), "rename", refuse)
    with pytest.raises(OqaError, match="was not deleted"):
        storage.delete(finished.name, force=True)
    assert (finished / "browser" / "evidence" / "a.png").is_file()


def test_the_same_from_the_command_line(finished, capsys):
    assert main(["session", "list"]) == 0 and f"{finished.name}  rtd  done" in capsys.readouterr().out
    assert main(["session", "delete", finished.name]) == 2 and finished.is_dir()
    assert main(["session", "delete", finished.name, "--force"]) == 0 and not finished.exists()
