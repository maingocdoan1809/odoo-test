import json
import threading
import urllib.request
from http.server import ThreadingHTTPServer

import pytest

from oqa import store
from oqa.web import server


@pytest.fixture()
def dash(tmp_path, monkeypatch):
    monkeypatch.setenv("OQA_HOME", str(tmp_path))
    store.init()
    sid = store.new_session("w", str(tmp_path / "wb.xlsx"), {}) if hasattr(store, "new_session") else None
    httpd = ThreadingHTTPServer(("127.0.0.1", 0), server.Handler)
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    yield sid, httpd.server_address[1]
    httpd.shutdown()


def test_every_dashboard_click_becomes_an_event_the_watcher_reads(dash):
    sid, port = dash
    if sid is None:
        pytest.skip("no session factory")
    for route, body in (("select", {"session": sid, "cases": {"C1": True, "C2": False}}), ("review", {"session": sid, "case": "C9", "skip": True}),
                        ("hint", {"session": sid, "case": "C1", "text": "try the Reverse wizard"})):
        req = urllib.request.Request(f"http://127.0.0.1:{port}/api/{route}", json.dumps(body).encode(), {"Content-Type": "application/json"})
        try:
            urllib.request.urlopen(req)
        except Exception:
            pass                                   # the action may be refused; the click is still reported
    actions = [e for e in store.events(sid) if e["kind"] == "dashboard_action"]
    assert [a["data"]["route"] for a in actions] == ["select", "review", "hint"]
    assert actions[0]["data"]["cases"] == ["C1"] and actions[2]["data"]["text"] == "try the Reverse wizard" and actions[2]["data"]["case"] == "C1"
    assert actions[1]["data"]["case"] == "C9"
