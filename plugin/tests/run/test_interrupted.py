"""A run that died (Ctrl+C, a crash, a reboot) while a command was on its way never sends that command twice."""
import json

import pytest

from oqa import home, session
from oqa.browser import client
from oqa.cli import main
from oqa.run import engine
from oqa.run.executor import DaemonExecutor
from tests.run.test_engine import CASE, RECIPE, FakeExecutor
from tests.run.test_run import GOOD, approved_session, fake_browser, ok, side_by_side  # noqa: F401 - fixtures


class Died(BaseException):
    pass


def die_at(monkeypatch, op, answered=True):
    """The next `op` reaches the browser, and the run ends before it learns what happened."""
    perform, left = DaemonExecutor.perform, [1]

    def once(self, command):
        if command["op"] == op and left:
            left.pop()
            if answered:
                perform(self, command)
            raise Died
        return perform(self, command)
    monkeypatch.setattr(DaemonExecutor, "perform", once)


def clicks(folder):
    return [e["op"] for e in session.command_events(folder) if e["event"] == "command"].count("click")


def test_a_click_that_was_sent_waits_for_the_ai_instead_of_being_sent_again(fake_browser, session_id, monkeypatch):
    folder = approved_session(session_id)
    fake_browser(f"run-{session_id}", {"expect": ok(actual="x"), "snapshot": ok(data={"controls": []})})
    die_at(monkeypatch, "click")
    run = ["run", session_id, "--headless", "--no-live"]
    with pytest.raises(Died):
        main(run)
    assert main(run) == 20 and clicks(folder) == 1
    request = home.read_json(session.request_file(folder, "TC-SO-01"))
    assert request["mode"] == "drive" and "effect unknown" in request["error"] and request["remaining"] == [3]
    assert [s["status"] for s in request["completed"]] == ["PASS", "PASS"]                              # what was proved stays proved
    assert main(run) == 20 and clicks(folder) == 1                                                       # and it keeps waiting
    client.call(f"run-{session_id}", "close")


def test_it_also_waits_when_the_browser_died_with_the_run(fake_browser, session_id, monkeypatch):
    folder = approved_session(session_id)
    script = {"expect": ok(actual="x"), "snapshot": ok(data={"controls": []})}
    monkeypatch.setattr(client, "start", lambda name, *a: None if client.alive(client.meta(name)) else fake_browser(name, script))
    die_at(monkeypatch, "click")
    with pytest.raises(Died):
        main(["run", session_id, "--headless", "--no-live"])
    client.call(f"run-{session_id}", "close")
    assert main(["run", session_id, "--headless", "--no-live"]) == 20 and clicks(folder) == 1
    client.call(f"run-{session_id}", "close")


def test_a_case_whose_records_have_their_own_names_starts_over_by_itself(side_by_side, monkeypatch):
    sid, folder, prepare = side_by_side
    prepare({"expect": ok(actual="x")})
    die_at(monkeypatch, "click")
    run = ["run", sid, "--no-live", "--parallel", "1"]
    with pytest.raises(Died):
        main(run)
    first = home.read_json(session.state_file(folder, "TC-SO-01"))["run_key"]
    assert main(run) == 0
    state = home.read_json(session.state_file(folder, "TC-SO-01"))
    assert state["status"] == "PASS" and state["run_key"] != first
    names = {e["input"]["values"]["client_order_ref"] for e in session.command_events(folder)
             if e["event"] == "command" and e["op"] == "set" and e["case"] == "TC-SO-01"}
    assert names == {f"AUTO_TEST_{first}", f"AUTO_TEST_{state['run_key']}"}


def test_a_command_that_may_be_repeated_just_goes_on(fake_browser, session_id, monkeypatch):
    folder = approved_session(session_id)
    fake_browser(f"run-{session_id}", {"expect": ok(actual="x")})
    die_at(monkeypatch, "set", answered=False)
    with pytest.raises(Died):
        main(["run", session_id, "--headless", "--no-live"])
    assert main(["run", session_id, "--headless", "--no-live"]) == 0
    ops = [e["op"] for e in session.command_events(folder) if e["event"] == "command"]
    assert ops.count("menu") == 1 and ops.count("new") == 1                                              # from the set, not from the start


@pytest.mark.parametrize("rows,held", [
    ([("intent", {})], True),
    ([("intent", {}), ("result", {"status": "ok"})], True),                                               # the cursor was not saved yet
    ([("intent", {}), ("result", {"status": "unknown"})], True),
    ([("intent", {}), ("result", {"status": "locator"})], False),                                          # nothing was done
    ([("intent", {}), ("result", {"status": "refused"})], False),
    ([("intent", {}), ("restart", {})], False),                                                           # the agent let it start again
    ([("intent", {"run": "an earlier attempt"})], False),
    ([("intent", {"command": "c1"})], False),
    ([("intent", {"case": "TC-9"})], False),
    ([], False)])
def test_the_journal_says_whether_the_command_was_on_its_way(tmp_path, rows, held):
    journal, state = home.Journal(tmp_path / "j.jsonl"), {**engine.new_state(), "cursor": 2}
    for event, details in rows:
        journal.add(event, **{"case": "TC-1", "command": "c3", "run": state["run_key"], **details})
    found = engine.CaseRun(CASE, RECIPE, FakeExecutor(), journal, state, lambda: None).interrupted()
    assert (found or {}).get("id") == ("c3" if held else None)


def test_a_line_cut_by_a_crash_hides_only_itself(tmp_path):
    path = tmp_path / "j.jsonl"
    home.Journal(path).add("intent", message="before\u2028after\x85end")                                   # characters str.splitlines() breaks on
    with path.open("a", encoding="utf-8") as stream:
        stream.write('{"seq": 2, "eve')
    journal = home.Journal(path)
    journal.add("result")
    assert [(e["seq"], e["event"]) for e in home.Journal(path).events()] == [(1, "intent"), (2, "result")]
    assert journal.events()[0]["message"] == "before\u2028after\x85end"
    assert len(path.read_text(encoding="utf-8").split("\n")) == 4 and json.loads(path.read_text(encoding="utf-8").split("\n")[2])["event"] == "result"
