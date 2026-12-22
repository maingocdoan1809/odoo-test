"""The background monitor: one line per event, silence when nothing changed, and a second look every minute."""
import pytest

from oqa.dashboard import inbox
from oqa.dashboard.watch import Watch, follow

COUNTS = {"PASS": 0, "FAIL": 0, "BLOCKED": 0}


class Clock:
    now = 1000.0

    def __call__(self):
        return self.now


@pytest.fixture
def world(ready_home):
    """(watch, clock, state): the state is what the dashboard would answer."""
    state = {"requests": [], "workspaces": [{"sessions": [{"id": "s-1", "phase": "ready", "counts": dict(COUNTS)}]}]}
    clock = Clock()
    return Watch(lambda: state, clock), clock, state


def show(state, phase, **counts):
    state["workspaces"][0]["sessions"][0] = {"id": "s-1", "phase": phase, "counts": {**COUNTS, **counts}}


def test_a_request_is_told_once_then_reminded_until_taken(world):
    watch, clock, _ = world
    made = inbox.create("analyze", {"workspace": "rtd"})
    assert watch.requests() == [f"NEW {made['id']} analyze (rtd). Take it: oqa dashboard next"]
    clock.now += 30
    assert watch.requests() == []
    clock.now += 31
    assert watch.requests()[0].startswith("STILL WAITING")
    assert inbox.agent_connected() and inbox.load(made["id"])["status"] == "pending"            # watching does not take it
    inbox.take_next()
    clock.now += 100
    assert watch.requests() == []


def test_a_request_made_while_the_agent_works_is_not_repeated(world):
    watch, clock, _ = world
    inbox.create("analyze", {})
    inbox.take_next()
    inbox.create("repair", {"session": "s-1"})
    assert len(watch.requests()) == 1
    clock.now += 500
    assert watch.requests() == []


def test_a_taken_request_without_news_is_stuck(world):
    watch, clock, state = world
    state["requests"] = [{"id": "r-1", "type": "bd", "status": "running", "params": {}, "created": 900, "updated": clock.now}]
    assert watch.state() == []
    clock.now += 240
    assert watch.state() == ["STUCK r-1 bd: taken, nothing reported for 4 min. Continue it, or finish it with done/fail"]
    clock.now += 60
    assert watch.state() == []


def test_a_session_tells_its_changes_and_a_pause_nobody_answers(world):
    watch, _, state = world
    assert watch.state() == []
    show(state, "running")
    assert watch.state() == ["SESSION s-1: ready -> running (no result)"]
    show(state, "paused", PASS=2)
    assert watch.state() == ["SESSION s-1: running -> paused (2 PASS)", "STUCK s-1: paused with no request for the agent. Look: oqa session show s-1"]
    assert watch.state() == []


def test_a_pause_with_a_request_and_one_given_up_are_not_stuck(world):
    watch, _, state = world
    request = {"id": "r-1", "type": "repair", "status": "failed", "params": {"session": "s-1"}, "created": 900, "updated": 1000.0}
    state["requests"] = [request]
    show(state, "paused")
    assert watch.state() == []                                                                  # the agent already gave this one up
    request["status"] = "done"
    assert watch.state()[0].startswith("STUCK s-1: paused")


def test_a_run_without_new_results_is_stuck_and_a_result_resets_it(world):
    watch, clock, state = world
    show(state, "running", PASS=1)
    watch.state()
    clock.now += 500
    show(state, "running", PASS=2)
    assert watch.state() == []
    clock.now += 500
    assert watch.state() == []
    clock.now += 200
    assert watch.state() == ["STUCK s-1: running, no new result for 11 min. Look: oqa session show s-1"]


def test_a_dashboard_that_stops_is_told_once_and_again_when_it_returns(ready_home):
    answers = iter([None, None, {"requests": [], "workspaces": []}])
    watch = Watch(lambda: next(answers))
    assert "DASHBOARD DOWN" in watch.state()[0]
    assert watch.state() == [] and watch.state() == ["DASHBOARD BACK"]


def test_follow_looks_at_requests_every_second_and_at_the_state_every_minute(ready_home):
    asked = []
    follow(lambda: asked.append(1) or {"requests": [], "workspaces": []}, 60, say=lambda line: None, sleep=lambda s: None, turns=121)
    assert len(asked) == 3


def test_a_second_agent_is_refused_until_it_takes_over(ready_home, monkeypatch, capsys):
    from oqa.cli import main
    monkeypatch.setenv("OQA_AGENT", "first")
    made = inbox.create("analyze", {})
    assert main(["dashboard", "next"]) == 0
    monkeypatch.setenv("OQA_AGENT", "second")
    assert main(["dashboard", "next"]) == 2 and "already listening" in capsys.readouterr().err
    assert main(["dashboard", "next", "--take-over"]) == 0 and inbox.load(made["id"])["agent"] == "second"
    monkeypatch.setenv("OQA_AGENT", "first")
    said = []
    follow(lambda: None, 60, say=said.append, sleep=lambda s: None, turns=5)
    assert len(said) == 1 and said[0].startswith("LISTENING ELSEWHERE")
