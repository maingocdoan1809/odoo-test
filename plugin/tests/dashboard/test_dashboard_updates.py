import json
from http.client import HTTPConnection
from queue import Queue
from threading import Event, Thread

from oqa import analyze, paths, store
from oqa.run.context import case_dir
from oqa.web import server


def test_session_timing_pauses_and_includes_replay_and_report(tmp_path, monkeypatch):
    clock = [100]
    monkeypatch.setattr(store.time, "time", lambda: clock[0])
    monkeypatch.setattr(server, "time", lambda: clock[0])
    sid = store.new_session("test", "workbook.xlsx")
    store.set_phase(sid, "REVIEW")
    assert server.state(sid)["timing"] is None
    clock[0] = 110
    analyze.confirm(sid, analyze.strategy_hash(sid))
    clock[0] = 111
    store.set_phase(sid, "RUN")
    clock[0] = 125
    assert server.state(sid)["timing"] == {"seconds": 15, "active": True}
    clock[0] = 130
    store.set_phase(sid, "STOPPED")
    clock[0] = 160
    assert server.state(sid)["timing"] == {"seconds": 20, "active": False}
    store.set_phase(sid, "RUN")
    clock[0] = 170
    store.set_phase(sid, "REPORT")
    clock[0] = 175
    assert server.state(sid)["timing"] == {"seconds": 35, "active": True}
    clock[0] = 180
    store.set_phase(sid, "DONE")
    clock[0] = 200
    assert server.state(sid)["timing"] == {"seconds": 40, "active": False}


def test_replay_runs_the_passed_script_once_and_records_a_separate_result(tmp_path, monkeypatch):
    sid = store.new_session("test", "workbook.xlsx")
    store.add_cases(sid, [{"id": "C1"}, {"id": "C2"}])
    script = tmp_path / "approved.py"
    script.write_text('def test(o, data):\n    with o.step(1):\n        o.expect_visible(view="form")\n', encoding="utf-8")
    original = {"verdict": "PASS", "run_keys": []}
    store.update_case(sid, "C1", status="DONE", verdict="PASS", script=str(script), result=original, replay={"status": "PASS"})
    store.update_case(sid, "C2", status="DONE", verdict="FAIL", script=str(script))
    store.update_session_data(sid, confirmed=analyze.strategy_hash(sid))
    store.set_phase(sid, "DONE")
    queue = Queue()
    running, release = Event(), Event()
    runs = []

    def runner(session, case, source, out, run_id, *, headless):
        assert headless is False
        runs.append((session["id"], case["id"], source, out, run_id))
        running.set()
        assert release.wait(4)
        image = out / "step.png"
        result = {"verdict": "FAIL", "error": "Screen changed", "steps": [{"n": 1, "evidence": [{"path": str(image)}]}]}
        paths.write_json(out / "result.json", result)
        image.touch()
        return result

    monkeypatch.setattr(server.replay, "_replay_queue", queue)
    monkeypatch.setattr(server.replay, "_run_subprocess", runner)
    dashboard, _ = server.serve(port=0, open_browser=False)
    worker = Thread(target=dashboard.serve_forever, daemon=True)
    worker.start()
    client = HTTPConnection("127.0.0.1", dashboard.server_port, timeout=4)

    def post(route, case):
        client.request("POST", route, body=json.dumps({"session": sid, "case": case}))
        response = client.getresponse()
        return response.status, json.loads(response.read())

    try:
        assert post("/api/replay", "C2")[0] == 400
        assert post("/api/replay", "C1") == (202, {"queued": True})
        assert running.wait(2)
        assert server.state(sid)["pending_replays"] == ["C1"]
        assert post("/api/replay", "C1") == (202, {"queued": False})
        assert post("/api/rerun", "C1")[0] == 400
        release.set()
        queue.join()
        _, _, source, out, run_id = runs[0]
        assert len(runs) == 1 and source == script and out.name == run_id and out.parent.name == "replay"
        state = server.state(sid)
        case = state["cases"][0]
        assert not state["pending_replays"] and state["session"]["phase"] == "DONE"
        assert case["verdict"] == "PASS" and case["result"] == original
        assert case["replay"]["status"] == "FAIL" and case["replay"]["error"] == "Screen changed"
        assert case["replay"]["result_file"] == str(out / "result.json")
        assert case["replay"]["evidence"] == [str(out / "step.png")]
        assert [event["kind"] for event in state["case_activity"]["C1"]] == ["replay_requested", "replay"]
    finally:
        release.set()
        client.close()
        dashboard.shutdown()
        dashboard.server_close()
        worker.join(timeout=4)


def test_sse_notifies_after_a_commit_on_another_connection(tmp_path, monkeypatch):
    monkeypatch.setenv("OQA_HOME", str(tmp_path))
    sid = store.new_session("test", "workbook.xlsx")
    store.add_cases(sid, [{"id": "C1"}])
    dashboard, _ = server.serve(port=0, open_browser=False)
    worker = Thread(target=dashboard.serve_forever, daemon=True)
    worker.start()
    client = HTTPConnection("127.0.0.1", dashboard.server_port, timeout=4)
    try:
        client.request("GET", "/api/updates")
        response = client.getresponse()
        assert response.getheader("Content-Type") == "text/event-stream"

        def read_change():
            assert response.readline() == b"event: change\n"
            assert response.readline() == b"data: {}\n"
            assert response.readline() == b"\n"

        read_change()
        # Case updates can commit without creating a separate row in events.
        store.update_case(sid, "C1", status="RUNNING")
        read_change()
        assert server.state(sid)["cases"][0]["status"] == "RUNNING"
        response.close()
    finally:
        client.close()
        dashboard.shutdown()
        dashboard.server_close()
        worker.join(timeout=4)


