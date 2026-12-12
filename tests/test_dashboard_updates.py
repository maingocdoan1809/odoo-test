import json
from http.client import HTTPConnection
from queue import Queue
from threading import Event, Thread

from oqa import analyze, paths, store
from oqa.run.context import case_dir
from oqa.web import case_artifacts, server


def test_case_artifacts_show_the_live_retry_and_knowledge_in_its_mailbox(tmp_path, monkeypatch):
    monkeypatch.setenv("OQA_HOME", str(tmp_path))
    sid = store.new_session("test", "workbook.xlsx")
    store.add_cases(sid, [{"id": "C1"}])
    folder = case_dir(sid, "C1")
    paths.write_text(folder / "brief.md", "## Known about this project (topic-matched)\n- Knowledge trong brief")
    paths.write_text(folder / "script.py", "old script")
    store.update_case(sid, "C1", status="RUNNING", attempts=2)
    assert case_artifacts.read_case(sid, "C1")["script"] is None
    paths.write_text(folder / "retry2" / "script.py", "# Script đang chạy")
    paths.write_text(folder / "mail" / "turn-01.md", "## Known about this project (topic-matched)\n- Đúng knowledge\n\n"
                     "## Unrelated\nignore me")
    paths.write_text(folder / "mail" / "read-01.flag", "")
    paths.write_text(folder / "mail" / "turn-02.md", "## Operator hints for this testcase\n- Gợi ý bổ sung")
    data = case_artifacts.read_case(sid, "C1")
    assert data["attempt"] == 2 and data["script"]["text"] == "# Script đang chạy"
    assert data["brief"]["text"].endswith("Knowledge trong brief")
    assert [(item["turn"], item["opened"], item["text"]) for item in data["knowledge"]] == [
        (1, True, "- Đúng knowledge"), (2, False, "- Gợi ý bổ sung")]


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


def test_post_hint_can_retry_a_blocked_case_without_changing_approval(tmp_path, monkeypatch):
    monkeypatch.setenv("OQA_HOME", str(tmp_path))
    sid = store.new_session("test", "workbook.xlsx")
    store.add_cases(sid, [{"id": "C1"}])
    sha = analyze.strategy_hash(sid)
    store.update_session_data(sid, confirmed=sha)
    store.update_case(sid, "C1", status="DONE", verdict="NEEDS_FIX", result={"verdict": "NEEDS_FIX"})
    store.set_phase(sid, "DONE")
    started = Event()
    monkeypatch.setattr(server.flow, "run_session", lambda retry_sid: started.set() if retry_sid == sid else None)
    dashboard, _ = server.serve(port=0, open_browser=False)
    worker = Thread(target=dashboard.serve_forever, daemon=True)
    worker.start()
    client = HTTPConnection("127.0.0.1", dashboard.server_port, timeout=4)
    try:
        assert server.state(sid)["counts"] == {"BLOCKED": 1}
        for index in (1, 2):
            client.request("POST", "/api/hint", body=json.dumps({"session": sid, "case": "C1", "text": f"Hint {index}"}))
            response = client.getresponse()
            assert response.status == 200
            assert json.loads(response.read())["start"] == (index == 1)
        assert started.wait(1)
        state = server.state(sid)
        assert state["counts"] == {"QUEUED": 1}
        assert state["sha"] == state["session"]["data"]["confirmed"] == sha
        assert [hint["data"]["text"] for hint in state["hints"]] == ["Hint 1", "Hint 2"]
    finally:
        client.close()
        dashboard.shutdown()
        dashboard.server_close()
        worker.join(timeout=4)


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

    monkeypatch.setattr(server.flow, "_replay_queue", queue)
    monkeypatch.setattr(server.flow, "_run_subprocess", runner)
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


def test_a_hint_sent_after_the_last_agent_call_queues_a_blocked_case(tmp_path, monkeypatch):
    monkeypatch.setenv("OQA_HOME", str(tmp_path))
    sid = store.new_session("test", "workbook.xlsx")
    store.add_cases(sid, [{"id": "C1"}])
    store.set_phase(sid, "RUN")
    store.update_case(sid, "C1", status="RUNNING")
    assert store.submit_case_hint(sid, "C1", "Open the detail tab.")["queued"] is False
    result = {"verdict": "BLOCKED", "error": "No supported control found"}
    assert store.finish_case(sid, "C1", result, None, 1, last_hint=0)
    assert not store.advance_if_idle(sid, "RUN", "REPORT")
    hint_id = store.case_hints(sid, "C1")[0]["rowid"]
    assert not store.finish_case(sid, "C1", result, None, 2, last_hint=hint_id)
    assert store.advance_if_idle(sid, "RUN", "REPORT")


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


def test_case_activity_reads_the_complete_case_and_can_advance_by_event_id(tmp_path):
    sid = store.new_session("test", "workbook.xlsx")
    for n in range(33):
        store.event(sid, "step_finished", "C1", {"step": n + 1, "status": "PASS"})
    store.event(sid, "case_done", "C2", {"verdict": "PASS"})
    dashboard, _ = server.serve(port=0, open_browser=False)
    worker = Thread(target=dashboard.serve_forever, daemon=True)
    worker.start()
    client = HTTPConnection("127.0.0.1", dashboard.server_port, timeout=4)

    def activity(after=0):
        client.request("GET", f"/api/case-activity?session={sid}&case=C1&after={after}")
        response = client.getresponse()
        assert response.status == 200
        return json.loads(response.read())

    try:
        history = activity()
        assert len(history) == 33 and all(event["case_id"] == "C1" for event in history)
        assert [e["data"]["step"] for e in activity(history[-2]["rowid"])] == [33]
    finally:
        client.close()
        dashboard.shutdown()
        dashboard.server_close()
        worker.join(timeout=4)


def test_live_process_stores_progress_frames_and_returns_only_the_run_result(tmp_path, monkeypatch):
    from io import StringIO

    from oqa.runner import LiveProc

    sid = store.new_session("test", "workbook.xlsx")
    frames = [
        {"ready": True},
        {"progress": {"n": 2, "status": "RUNNING", "title": "Test a tab"}},
        {"progress": {"n": 2, "status": "PASS", "evidence": [{"path": "step.png"}]}},
        {"verdict": "PASS", "steps": [{"n": 2, "status": "PASS"}]},
    ]
    class Child:
        stdin = StringIO()
        stdout = StringIO("".join(json.dumps(frame) + "\n" for frame in frames))

    child = Child()
    monkeypatch.setattr("oqa.runner._children", set())
    monkeypatch.setattr("oqa.runner._launch_case", lambda *args, **kwargs: child)
    live = LiveProc({"id": sid}, {"id": "C1"}, tmp_path, "data-run")
    assert live.run("test.py", start=2) == frames[-1]
    events = store.events(sid, case_id="C1")
    assert [event["kind"] for event in events] == [
        "execution_started", "step_started", "step_finished", "execution_finished",
    ]
    assert events[0]["data"]["resumed_from"] == 2
    assert events[2]["data"]["step"] == 2 and events[2]["data"]["evidence"] == [{"path": "step.png"}]
    assert len({event["data"]["execution"] for event in events}) == 1
