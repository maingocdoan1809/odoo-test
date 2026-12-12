from threading import Barrier, Lock
from concurrent.futures import ThreadPoolExecutor

import pytest

from oqa import analyze, cli, flow, report, session_cmds, store, workspace
from oqa.run import mailbox
from oqa.run.deadline import Deadline, DeadlineExceeded


def _session(tmp_path, monkeypatch, ids, **limits):
    monkeypatch.setenv("OQA_HOME", str(tmp_path))
    workspace.save("timed", {})
    session = store.new_session("timed", "cases.xlsx", limits)
    store.add_cases(session, [{"id": case} for case in ids])
    for case in ids:
        store.update_case(session, case, analysis={"verdict": "ready", "steps": [{"n": 1}]})
    store.set_phase(session, "REVIEW")
    analyze.confirm(session, analyze.strategy_hash(session))
    return session


def test_timed_cases_and_their_replays_run_in_parallel(tmp_path, monkeypatch):
    ids = ["A", "B", "C"]
    session = _session(tmp_path, monkeypatch, ids, case_timeout=120, run_timeout=240, workers=3)
    writing, replaying = Barrier(3, timeout=4), Barrier(3, timeout=4)
    lock, budgets = Lock(), {}

    def run(sid, cid, *, ask, runner, rpc, deadline):
        with lock:
            budgets[cid] = deadline
        writing.wait()
        store.update_case(sid, cid, status="DONE", verdict="PASS", result={"verdict": "PASS"})
        return {"verdict": "PASS"}

    def replay(sid, cid, execute):
        assert execute.keywords["deadline"] is budgets[cid]
        replaying.wait()
        result = {"status": "PASS"}
        store.update_case(sid, cid, replay=result)
        return result

    monkeypatch.setattr(flow, "run_case", run)
    monkeypatch.setattr(flow.replay, "run_bounded", replay)
    monkeypatch.setattr(report, "write", lambda _: None)
    flow.run_session(session, runner=lambda: None)

    assert store.session(session)["phase"] == "DONE"
    assert all(case["replay"]["status"] == "PASS" for case in store.cases(session))
    timings = [event for event in store.events(session) if event["kind"] == "case_timing"]
    assert {event["case_id"] for event in timings} == set(ids)
    assert all(event["data"]["seconds"] <= 120 for event in timings)


def test_timed_mailbox_uses_the_case_deadline_instead_of_wall_timeout(tmp_path, monkeypatch):
    session = _session(tmp_path, monkeypatch, ["A"])
    parent = Deadline(0.03, "Session")
    deadline = Deadline(120, "Case", parent)
    box = mailbox.Mailbox(session, "A", deadline=deadline, timeout=60, poll=0.2)
    with pytest.raises(DeadlineExceeded, match="Case time limit reached"):
        box("write", "The case is ready.")
    assert deadline.remaining() == 0


def test_parallel_workers_claim_each_published_attempt_once(tmp_path, monkeypatch):
    session = _session(tmp_path, monkeypatch, ["A", "B", "C"])
    for cid in ("A", "B", "C"):
        store.update_case(session, cid, attempts=2, status="RUNNING")
        store.event(session, "agent_waiting", cid, {"attempt": 1})
    assert store.claim_case(session, "stale") is None
    for cid in ("A", "B", "C"):
        store.event(session, "agent_waiting", cid, {"attempt": 2})
    with ThreadPoolExecutor(max_workers=4) as pool:
        results = list(pool.map(lambda worker: store.claim_case(session, worker), ("one", "two", "three", "four")))
    assert sorted(cid for cid in results if cid) == ["A", "B", "C"]
    assert results.count(None) == 1


def test_timed_case_prepares_its_browser_before_requesting_the_script(tmp_path, monkeypatch):
    session = _session(tmp_path, monkeypatch, ["A"])
    events = []

    class Browser:
        def __init__(self, *args, deadline):
            events.append("prepare")

        def run(self, path, start):
            events.append("run")
            return {"verdict": "PASS", "steps": [{"n": 1, "status": "PASS", "checks": [{"detail": "The form is visible."}]}]}

        def inspect(self):
            return {}

        def close(self, **options):
            events.append("close")

    def ask(role, prompt, **options):
        if role == "write":
            events.append("write")
            return 'def test(o, data):\n    with o.step(1, "Open form"):\n        o.expect_form(new=True)\n'
        return "VERDICT PASS [RUN]: The form is visible."

    monkeypatch.setattr(flow, "LiveProc", Browser)
    result = flow.run_case(session, "A", ask=ask, deadline=Deadline(30, "Case"))
    assert result["verdict"] == "PASS"
    assert events == ["prepare", "write", "run", "close"]


def test_worker_reply_can_continue_without_a_separate_claim_command(tmp_path, monkeypatch, capsys):
    answer = tmp_path / "answer.txt"
    answer.write_text("VERDICT PASS: visible.", encoding="utf-8")
    monkeypatch.setattr(mailbox, "reply", lambda *_: "turn-02")
    monkeypatch.setattr(mailbox, "next_turn", lambda *_, **__: 'DONE {"verdict":"PASS"}')
    claims = []
    monkeypatch.setattr(session_cmds, "_claim", lambda args: claims.append((args.session, args.worker)))
    assert cli.main(["session", "reply", "--session", "S", "--case", "A", "--continue-as", "worker-A", str(answer)]) == 0
    assert "CASE DONE A" in capsys.readouterr().out
    assert claims == [("S", "worker-A")]
