import json
import threading
import time

import pytest

from oqa import OqaError, cli, store
from oqa.web import server

from test_host_flow import _session


def _ask(sid, question="Which team?", extra=()):
    return cli.main(["session", "ask", "--session", sid, "--case", "C1", question, *extra])


def test_ask_shows_the_question_on_the_dashboard_and_returns_the_answer(tmp_path, capsys):
    sid = _session(tmp_path)

    def user():                                          # the user answers on the dashboard while the agent waits
        for _ in range(100):
            open_ = [q for q in server.state(sid)["questions"] if not q["answer"]]
            if open_:
                store.answer_question(sid, open_[0]["id"], "Use team 7")
                return
            time.sleep(0.05)

    thread = threading.Thread(target=user)
    thread.start()
    assert _ask(sid, extra=["--options", "Team 7|Team 8", "--wait", "10"]) == 0
    thread.join(5)
    out = capsys.readouterr().out
    assert "ANSWER from the user: Use team 7" in out
    [q] = server.state(sid)["questions"]
    assert q["case_id"] == "C1" and q["text"] == "Which team?" and q["options"] == ["Team 7", "Team 8"] and q["answer"]["text"] == "Use team 7"


def test_no_answer_tells_the_agent_to_keep_waiting(tmp_path, capsys):
    sid = _session(tmp_path)
    assert _ask(sid, extra=["--wait", "0"]) == 0
    assert "NO ANSWER YET" in capsys.readouterr().out
    [q] = server.state(sid)["questions"]
    assert q["answer"] is None
    store.answer_question(sid, q["id"], "ok")
    assert cli.main(["session", "answer", "--session", sid, "--case", "C1", "--wait", "0"]) == 0
    assert "ANSWER from the user: ok" in capsys.readouterr().out


def test_a_question_is_answered_once_and_the_text_is_checked(tmp_path):
    sid = _session(tmp_path)
    _ask(sid, extra=["--wait", "0"])
    [q] = store.questions(sid)
    with pytest.raises(OqaError):
        store.answer_question(sid, q["id"], "   ")
    with pytest.raises(OqaError):
        store.answer_question(sid, q["id"] + 99, "x")
    store.answer_question(sid, q["id"], "first")
    with pytest.raises(OqaError):
        store.answer_question(sid, q["id"], "second")


def test_answer_route_records_the_answer(tmp_path):
    from http.client import HTTPConnection
    sid = _session(tmp_path)
    _ask(sid, extra=["--wait", "0"])
    [q] = store.questions(sid)
    srv, url = server.serve(0, open_browser=False)
    thread = threading.Thread(target=srv.serve_forever, daemon=True)
    thread.start()
    try:
        conn = HTTPConnection("127.0.0.1", srv.server_address[1])
        conn.request("POST", "/api/answer", json.dumps({"session": sid, "question": q["id"], "text": "from the page"}), {"Content-Type": "application/json"})
        assert conn.getresponse().status == 200
    finally:
        srv.shutdown()
    assert store.questions(sid)[0]["answer"]["text"] == "from the page"
