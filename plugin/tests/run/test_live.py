"""A case that did not pass runs again in the side lane of the run that goes on, and only with a script that promises the same."""
import threading

import pytest

from oqa import home, session
from oqa.run import live, report
from tests.run.test_pool import Executor, Reviewer, of, run_pool, script, statuses, until  # noqa: F401 - fixtures


def case_script(label="Right", expected="Done", **more):
    return {"commands": [{"id": "c0", "step": 1, "op": "set", "args": {"values": {"name": "A{run}"}}}, {"id": "c1", "step": 1, "op": "click", "args": {"label": label}},
                         {"id": "c2", "step": 1, "op": "expect.field", "args": {"name": "state", "equals": expected}}],
            "expected": [{"step": 1, "check": "c2"}], **more}


@pytest.fixture
def odoo_that_shows_done(monkeypatch):
    """The click labelled `Wrong` opens the wrong screen: the check sees something else. `gate` holds the other case in the main lane."""
    gate, screens = threading.Event(), {}

    def perform(self, command):
        with self.browsers.lock:
            self.browsers.log.append((self.case, command["id"], command["op"], str(command["args"]), self.name))
        if command["op"] == "click":
            screens[self.name] = "Draft" if command["args"]["label"] == "Wrong" else "Done"
            if command["args"]["label"] == "Slow":
                gate.wait(20)
            return {"status": "ok", "value": None}
        if not command["op"].startswith("expect."):
            return {"status": "ok", "value": None}
        seen = screens.get(self.name, "Done")
        return {"status": "ok" if seen == command["args"]["equals"] else "mismatch", "actual": seen, "message": f"saw {seen}"}
    monkeypatch.setattr(Executor, "perform", perform)
    return gate


def test_the_corrected_case_runs_beside_the_main_lane_and_the_run_ends_after_both(run_pool, odoo_that_shows_done):
    agent, ended, folder = Reviewer(run_pool.folder), [], run_pool.folder
    scripts = {"TC-001": case_script("Wrong"), "TC-002": case_script("Slow")}
    for case_id, recipe in scripts.items():
        home.write_json(folder / "recipes" / f"{case_id}.json", recipe)
    now = dict(scripts)
    thread = threading.Thread(target=lambda: ended.append(run_pool(scripts, agent, parallel=1, latest=lambda case, recipe: now[case["id"]])))
    thread.start()
    assert until(lambda: agent.looked == ["TC-001"])
    now["TC-001"] = case_script("Right")
    home.write_json(folder / "recipes" / "TC-001.json", now["TC-001"])
    live.ask(folder, "TC-001", now["TC-001"])
    agent.open.clear()
    result = folder / "results" / "TC-001.json"
    assert until(lambda: (home.read_json(result) or {}).get("status") == "PASS")     # while TC-002 is still in the main lane
    assert thread.is_alive() and not (folder / "results" / "TC-002.json").is_file()
    odoo_that_shows_done.set()
    thread.join(20)
    made = ended[0][0]
    assert statuses(made) == ["PASS", "PASS"]
    lanes = {row[4] for row in of(run_pool.browsers, "TC-001") if row[3].find("Right") >= 0}
    assert lanes and lanes.isdisjoint(row[4] for row in of(run_pool.browsers, "TC-002"))
    first = made.results["TC-001"]["first"]
    assert first["status"] == "FAIL" and first["changes"][0].startswith("changed c1:")
    assert "First run: FAIL" in report.first_run(made.results["TC-001"])


def failed(recipe, **more):
    return {"status": "FAIL", "promised": live.promise(recipe), "steps": {}, **more}


@pytest.mark.parametrize("state,after,why", [
    ({}, case_script(expected="Draft"), "expected result"),
    ({}, case_script(commands=[{"id": "c1", "step": 1, "op": "click", "args": {"label": "Right"}}]), "expected result"),
    ({}, {**case_script(), "data": {"records": []}}, "test data"),
    ({"reruns": live.AGAIN_LIMIT}, case_script(), "already ran again"),
    ({"status": "PASS"}, case_script(), "did not pass"),
    ({"steps": {"1": {"commands": [{"op": "save", "status": "ok"}]}}, "promised": None}, case_script(), "was not kept"),
])
def test_a_rerun_that_could_prove_less_is_refused(state, after, why):
    assert why in live.refusal({**failed(case_script()), **state}, after)


def test_changing_where_to_look_is_allowed_and_entered_values_are_not_changed():
    before = case_script()
    after = case_script()
    after["commands"][2]["args"]["name"] = "stage"
    assert live.refusal(failed(before), after) == ""
    assert "enters" in live.refusal(failed(script()), {**script(), "commands": [{**script()["commands"][0], "args": {"values": {"name": "B{run}"}}}, *script()["commands"][1:]]})


def test_the_run_refuses_a_script_that_changed_the_expected_value(run_pool, odoo_that_shows_done):
    agent, folder, said = Reviewer(run_pool.folder), run_pool.folder, []
    scripts = {"TC-001": case_script("Wrong")}
    weaker = case_script("Wrong", expected="Draft")

    def review(case_id):
        home.write_json(folder / "recipes" / "TC-001.json", weaker)
        home.write_json(folder / "rerun" / "TC-001.request.json", {})            # past the check of the command line
        said.append(case_id)
    agent.review = review
    home.write_json(folder / "recipes" / "TC-001.json", scripts["TC-001"])
    made, _ = run_pool(scripts, agent, latest=lambda case, recipe: weaker if said else recipe)
    assert statuses(made) == ["FAIL"] and not live.asked(folder)
    assert home.read_json(session.state_file(folder, "TC-001"))["status"] == "FAIL"
    assert any(row["event"] == "rerun-refused" for row in home.read_journal(folder / "journal.jsonl"))


def test_records_with_fixed_names_are_not_made_twice():
    fixed = {"commands": [{"id": "c1", "step": 1, "op": "save", "args": {}}, case_script()["commands"][2]], "expected": [{"step": 1, "check": "c2"}]}
    state = failed(fixed, steps={"1": {"commands": [{"op": "save", "status": "ok"}]}})
    assert "a second run would meet" in live.refusal(state, fixed)
