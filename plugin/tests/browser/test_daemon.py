from pathlib import Path
import os
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor
from threading import Event, Thread, get_ident
from unittest.mock import Mock

import pytest

from oqa.runtime import client as daemon
from oqa.daemon.server import Owner, monotonic, validate


def test_queue_serializes_four_sessions_and_does_not_expire_while_busy():
    calls, busy, release = [], Event(), Event()
    offset = 0
    def perform(req):
        calls.append((get_ident(), req["session"]))
        busy.set()
        assert release.wait(2)
        return {"ok": True}

    browsers = Mock(handle=perform)
    owner = Owner(browsers, ttl=.2, clock=lambda: monotonic() + offset)
    thread = Thread(target=owner.run)
    thread.start()
    with ThreadPoolExecutor(4) as pool:
        jobs = [pool.submit(owner.submit, validate({"session": str(i), "command": "state"})) for i in range(4)]
        assert busy.wait(1)
        offset = owner.ttl + 1
        assert thread.is_alive() and len(calls) == 1
        release.set()
        assert all(job.result()["ok"] for job in jobs)
    thread.join(2)
    assert not thread.is_alive()
    assert set(calls) == {(thread.ident, str(i)) for i in range(4)}
    browsers.stop.assert_called_once()


def test_write_timeout_not_replayed_and_expired_queue_skipped():
    busy, release = Event(), Event()
    def perform(req):
        busy.set()
        release.wait(2)
        return {"ok": True}
    browser = Mock(handle=Mock(side_effect=perform))
    owner = Owner(browser, ttl=.2)
    worker = Thread(target=owner.run)
    worker.start()
    request = validate({"command": "save", "timeout_s": .1, "write": True})
    with ThreadPoolExecutor(1) as pool:
        first = pool.submit(owner.submit, request)
        assert busy.wait(1)
        assert owner.submit(request)["code"] == "TIMEOUT"
        assert first.result()["code"] == "WRITE_OUTCOME_UNKNOWN"
    release.set()
    worker.join(2)
    browser.handle.assert_called_once()


@pytest.mark.parametrize("flag", [False, True])
def test_disconnect_after_write(monkeypatch, flag):
    assert validate({"command": "save", "write": flag})["write"]
    monkeypatch.setattr(daemon, "discover", lambda: {"pid": 1})
    send = Mock(side_effect=ConnectionResetError("reset"))
    monkeypatch.setattr(daemon, "send", send)
    result = daemon.execute({"command": "save", "write": flag})
    assert result["code"] == "WRITE_OUTCOME_UNKNOWN" and result["exit_code"] == 2
    send.assert_called_once()


@pytest.mark.parametrize("req", [{"session": "../bad"}, {"timeout_s": -1}, {"write": 1}, {"args": []}])
def test_invalid_input(req):
    with pytest.raises(ValueError):
        validate({"command": "state", **req})


def test_mutex_single_daemon_and_token(tmp_path, monkeypatch):
    monkeypatch.setenv("OQA_DAEMON_DIR", str(tmp_path / "daemon"))
    monkeypatch.setenv("OQA_DAEMON_TTL", "2")
    children = []
    popen = subprocess.Popen

    def track_child(*args, **kwargs):
        child = popen(*args, **kwargs)
        children.append(child)
        return child

    monkeypatch.setattr(daemon.subprocess, "Popen", track_child)
    with ThreadPoolExecutor(4) as pool:
        results = list(pool.map(lambda _: daemon.execute({"command": "sessions"}), range(4)))
    assert all(r["ok"] for r in results), results
    meta = daemon.discover()
    with pytest.raises(ConnectionError):
        daemon.send({**meta, "token": "invalid"}, {"command": "sessions"}, 1)
    assert daemon.discover() == meta
    assert len(children) == 1
    assert children[0].wait(timeout=6) == 0
    assert not daemon.discover()


@pytest.mark.skipif(sys.platform != "win32", reason="Windows Job Object")
def test_crashed_browser_owner_kills_child(tmp_path):
    import ctypes as ct
    from oqa.daemon.platform import kernel
    code = """
from oqa.daemon.platform import own_children
import subprocess, sys, time
own_children()
child = subprocess.Popen([sys.executable, '-c', 'import time;time.sleep(30)'], stdout=subprocess.DEVNULL)
print(child.pid,flush=True)
time.sleep(30)
"""
    env = dict(os.environ, PYTHONPATH=str(Path(__file__).resolve().parents[2]))
    proc = subprocess.Popen([sys.executable, "-c", code], env=env, stdout=subprocess.PIPE)
    k = kernel()
    k.OpenProcess.restype = ct.c_void_p
    try:
        handle = k.OpenProcess(0x100000, False, int(proc.stdout.readline()))
        assert handle
    finally:
        proc.kill()
        proc.wait(timeout=5)
    try:
        assert k.WaitForSingleObject(handle, 5000) == 0
    finally:
        k.CloseHandle(handle)


def test_binding_requires_approved_case_and_identity(monkeypatch):
    from oqa import analyze, store, runner
    from oqa.daemon.browser import approved_plan
    confirm = Mock()
    monkeypatch.setattr(analyze, "require_confirmed", confirm)
    monkeypatch.setattr(store, "session", lambda sid: {"ws": "rtd", "data": {"confirmed": "v1"}})
    case = {"selected": True, "analysis": {"profile": "qa"}}
    monkeypatch.setattr(store, "case", lambda sid, cid: case)
    monkeypatch.setattr(runner, "plan_of", lambda case: {"setup_allowed": [("a", "create")]})
    assert approved_plan("s", "C1", "rtd", "main", "qa")[0] == "v1"
    confirm.assert_called_once_with("s")
    for identity in [("rtd", "main", "admin"), ("other", "main", "qa"), ("rtd", "other", "qa")]:
        with pytest.raises(ValueError):
            approved_plan("s", "C1", *identity)
    case["selected"] = False
    with pytest.raises(ValueError):
        approved_plan("s", "C1", "rtd", "main", "qa")


def test_dispatch_preloads_live_kanban_metadata(monkeypatch):
    from oqa.daemon.browser import Browsers
    from oqa.odoo import meta
    from oqa.ui import vocab
    monkeypatch.setattr(vocab, "configure", Mock())
    screen = Mock(return_value={"views": {"kanban": {"attrs": {"can_open": "0"}}}})
    monkeypatch.setattr(meta, "screen", screen)
    live = Mock()
    live.o.screens = {}
    action = "hr.hr_department_kanban_action"
    for _ in range(2):
        Browsers.dispatch(live, {"command": "open", "args": {"action": action}})
    screen.assert_called_once_with(live.rpc, action)
    assert live.o.screens[action]["views"]["kanban"]["attrs"]["can_open"] == "0"
