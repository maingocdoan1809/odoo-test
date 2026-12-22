"""A browser that is busy, and one that closed in the middle of a run."""
import threading
from types import SimpleNamespace

import pytest

from oqa import home, session
from oqa.browser import client, daemon
from oqa.cli import main
from oqa.run.executor import DaemonExecutor
from tests.run.test_run import envelope, fake_browser, ok, side_by_side  # noqa: F401 - fixtures

def wait_until_closed(name):
    """`fake_browser` names the thread of a browser after it."""
    for thread in [t for t in threading.enumerate() if t.name == name]:
        thread.join(5)


CHECK = {"op": "expect.text", "args": {"text": "x"}, "id": "c1", "step": 1}


def test_a_browser_that_takes_a_slow_picture_is_busy_and_not_closed(fake_browser, monkeypatch):
    live = fake_browser("slow", {"expect": ok(actual="x")})
    send, entered, release = client.send, threading.Event(), threading.Event()
    monkeypatch.setattr(client, "send", lambda info, method, params, timeout: send(info, method, params, 0.2 if method == "ping" else timeout))

    def screenshot(path):
        entered.set()
        release.wait(10)
        open(path, "wb").close()
    live.page = SimpleNamespace(screenshot=screenshot)
    picture = threading.Thread(target=client.call, args=("slow", "capture", {"name": "live"}))
    picture.start()
    assert entered.wait(5)
    info = client.meta("slow")
    assert client.alive(info) and not client.idle(info)
    threading.Timer(0.5, release.set).start()
    assert DaemonExecutor("slow", client.directory("slow")).perform(CHECK)["status"] == "ok"          # it waited its turn
    picture.join()
    client.call("slow", "close")
    assert not client.alive(info)


def test_a_browser_lost_in_one_case_is_opened_again_for_the_next(side_by_side, monkeypatch):
    sid, folder, prepare = side_by_side
    prepare({"expect": ok(actual="x")})
    start, starts = client.start, []

    def counted(name, *args):
        if not client.alive(client.meta(name)):
            starts.append(name)
        return start(name, *args)
    monkeypatch.setattr(client, "start", counted)
    perform = DaemonExecutor.perform

    def crash_once(self, command):
        if len(starts) == 1 and command["op"].startswith("expect."):
            client.call(self.name, "close")
            wait_until_closed(self.name)
        return perform(self, command)
    monkeypatch.setattr(DaemonExecutor, "perform", crash_once)
    assert main(["run", sid, "--no-live", "--parallel", "1"]) == 11
    states = [home.read_json(session.state_file(folder, f"TC-SO-0{i}"))["status"] for i in (1, 2)]
    assert states == ["BLOCKED", "PASS"] and starts == [f"run-{sid}"] * 2
    assert "browser-lost" in [e["event"] for e in home.read_journal(folder / "journal.jsonl")]


def test_every_case_after_the_first_starts_on_the_first_account(side_by_side, monkeypatch):
    sid, _, prepare = side_by_side
    prepare({"expect": ok(actual="x")})
    resets = []
    monkeypatch.setattr(DaemonExecutor, "reset", lambda self: resets.append(self.name))
    assert main(["run", sid, "--no-live", "--parallel", "1"]) == 0
    assert resets == [f"run-{sid}"]                                                                      # one browser, two cases


def test_the_browser_process_ends_when_its_window_was_closed(fake_browser):
    playwright = pytest.importorskip("playwright.sync_api")
    with playwright.sync_playwright() as p:
        try:
            browser = p.chromium.launch()
        except playwright.Error:
            pytest.skip("no browser to launch")
        page = browser.new_page()
        live = SimpleNamespace(browser=browser, page=page)
        assert not daemon.window_closed(live)
        page.close()
        assert daemon.window_closed(live)
        browser.close()
        assert daemon.window_closed(live)
    lost = fake_browser("lost", {"expect": envelope(2, "TOOL_GAP", "TOOL", "Target closed")})
    lost.browser, lost.page = SimpleNamespace(is_connected=lambda: False), SimpleNamespace(wait_for_timeout=lambda ms: None)
    info = client.meta("lost")
    client.call("lost", "do", {"command": "expect", "args": {}, "op": "expect.text", "meta": {}})
    wait_until_closed("lost")
    assert not client.alive(info)
