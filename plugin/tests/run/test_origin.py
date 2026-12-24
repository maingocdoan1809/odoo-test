"""The writer of a script names where its test data comes from, and what nobody gave is seen by the user."""
import json
import re
from datetime import date
from pathlib import Path

import pytest

from fake_database import FakeDatabase
from oqa import home, workspace
from oqa.cli import main
from oqa.recipe import data as plan
from oqa.recipe import origin, strict
from oqa.run import report as report_module
from oqa.run.data.preflight import Preflight

REFERENCE = Path(__file__).resolve().parents[2] / "skills" / "start" / "data-reference.md"
CELLS = {"TC!C12": "stage = done", "Data!B7": "360"}


def check(data, commands="x"):
    return origin.problems({"commands": [{"op": "playwright", "args": {"code": commands}}], "data": data}, CELLS.get, "AUTO_TEST_")


def records(**values):
    return {"records": [{"id": "a", "model": "task", "values": values}]}


def test_every_written_value_has_a_source():
    data = {**records(name="AUTO_TEST_{n}", stage="done", late=True, parent={"record": "x"}, number={"pick": "t"}), "from": {"TC!C12": ["stage"]}}
    assert check(data) == ['data.from names no source for late. Write the cell of the testcase, "BD ...", or "assumed: <why>"']
    data["from"]["assumed: BD 5.1 says late is over 1800 s"] = ["late"]
    assert check(data) == [] and origin.assumed(data) == {"late": "BD 5.1 says late is over 1800 s"}


@pytest.mark.parametrize("source,said", [("TC!Z99", "no text in these cells"), ("assumed: ok", "say why"), ("the testcase", "no text"), ("BD 5.1.2", None), ("TC!C12", None)])
def test_a_source_must_be_one(source, said):
    found = check({**records(stage="done"), "from": {source: ["stage"]}})
    assert (said in found[0]) if said else found == []


def test_a_source_for_a_field_that_is_not_there_is_a_typo():
    assert "names stge, which data does not write" in check({**records(stage="done"), "from": {"TC!C12": ["stage", "stge"]}})[0]


def test_records_say_everything_the_screen_counts_by():
    data = {"none": [{"model": "task", "domain": [["stage", "=", "done"], ["sla.name", "=", "A"], ["group", "=", False]], "hide": {"color": "x"}}],
            **records(stage="done", sla={"record": "s"}), "from": {"TC!C12": ["stage"]}}
    hide, left = check(data)
    assert "hide changes color, but the domain does not ask for it" in hide and "the screen counts by group" in left


def test_the_example_of_the_reference_is_right_by_our_own_rules():
    text = REFERENCE.read_text(encoding="utf-8")
    data = json.loads("{" + re.search(r"```json\n(.*?)```", text, re.S)[1] + "}")["data"]
    recipe = {"commands": [], "data": data}
    assert plan.problems(data) == [] and origin.problems(recipe, lambda ref: "text", "AUTO_TEST_") == []
    keys = {*plan.KEYS, "from", "may_differ", "hide", "reuse", "each", "count", "pick", "as", "unique", "over", "page"}
    assert {key for key in keys if f"`{key}`" not in text and f'"{key}"' not in text} == set()


@pytest.fixture
def ask(ready_home):
    server = FakeDatabase({"ticket": {1: {"number": "N1"}}, "param": {1: {"key": "a"}, 2: {"key": "a"}}})
    home.write_json(workspace.path("w"), {"name": "w", "envs": {"main": {"url": server.url, "db": "demo"}}, "profiles": {"admin": {"login": "admin"}}})
    workspace.set_secret("w/main/admin", "secret")
    look = Preflight("w")
    yield lambda data: look.problems(data, date(2026, 12, 24)), server
    assert not any(method in ("create", "write", "unlink", "load") for _, method in server.calls)
    server.close()


@pytest.mark.parametrize("data,said", [
    (records(name="x"), None), (records(nothing=1), "no field nothing"), (records(late=True), "Odoo computes task.late itself"),
    ({"change": [{"model": "param", "domain": [["key", "=", "a"]], "values": {"value": "1"}}]}, "finds 2 records of param"),
    (records(number={"pick": "ticket", "domain": [["number", "=", "N7"]], "field": "number"}), "no record of ticket matches"),
    (records(number={"pick": "ticket", "domain": [["number", "=", "N1"]], "field": "number"}), None),
    ({"none": [{"model": "task", "domain": [["start", ">=", "{month+0:first}"]]}]}, None)])
def test_the_data_is_compared_with_odoo_before_anybody_runs_it(ask, data, said):
    problems, _ = ask
    found = problems(data)
    assert (said in found[0]) if said else found == []


def test_the_same_question_is_asked_once(ask):
    problems, server = ask
    for _ in range(50):
        problems(records(number={"pick": "ticket", "domain": [["number", "=", "N1"]], "field": "number"}))
    assert len(server.calls) <= 4


def test_data_changed_after_a_fail_is_noted(two_cases, capsys):
    from oqa import session
    from oqa.run import prepared, report
    folder = session.find(two_cases)
    path = folder / "recipes" / "TC-SO-01.json"
    recipe = {**home.read_json(path), "data": records(stage="done")}

    def approve(value):
        recipe["data"] = records(stage=value)
        home.write_json(path, recipe)
        capsys.readouterr()
        assert main(["recipe", "approve", two_cases, "--case", "TC-SO-01", "--offline"]) == 0
        return "changed after the case had failed" in capsys.readouterr().out
    approve("done")
    assert not approve("other")                                                                           # nothing failed yet
    home.Journal(folder / "journal.jsonl").add("case-end", case="TC-SO-01", status="FAIL")
    assert not approve("other") and approve("fits")
    prepared.loaded(folder, "TC-SO-01", "s", prepared.log_of({**records(stage="fits"), "from": {"assumed: nobody says it": ["stage"]}}, None))
    log = prepared.of(folder, "TC-SO-01", recipe)
    note = report.data_rows(log)[0][5]
    assert "CHANGED AFTER THIS CASE HAD FAILED" in note and "Assumed by the AI, not in the testcase: stage (nobody says it)" in note
    assert report.data_summary(log).endswith("DATA CHANGED AFTER A FAIL")


def test_a_source_can_be_for_one_record_and_a_borrowed_one_needs_its_own():
    data = {"records": [{"id": "sla", "model": "sla", "values": {"name": "A"}}, {"id": "acc", "model": "acc", "values": {"name": "B", "level": {"pick": "p", "domain": [["name", "=", "low"]]}}}],
            "from": {"TC!C12": ["sla.name"]}}
    assert "no source for acc.name, level." in check(data)[0]
    data["from"]["assumed: the database has no P5, low is outside P1 to P4 too"] = ["acc.name", "level"]
    assert check(data) == []


def test_open_cannot_open_a_screen_the_project_draws(ask, monkeypatch):
    from oqa.odoo.rpc import Odoo
    monkeypatch.setattr(Odoo, "xmlid", lambda self, xmlid: ("ir.actions.client", 3))
    problems, _ = ask
    look = problems.__closure__[0].cell_contents
    assert "Go there with `playwright`" in look.screens([{"id": "c1", "op": "open", "args": {"action": "x.y"}}, {"id": "c2", "op": "new", "args": {}}])[0]


def looks(code, why="Check that this is ケース一覧", **more):
    return {"commands": [{"step": 4, "op": "expect.playwright", "args": {"code": code, "why": why}}], **more}


STEP = {"steps": [{"n": 4, "expected": 'the screen is ケース一覧, "Case List"', "expected_source": {"quote": 'Go to ケース一覧 "Case List"'}}]}


@pytest.mark.parametrize("recipe,missing", [
    (looks("has_text('ケース')"), "ケース一覧, Case List"), (looks("has_text('ケース 一覧') or has_text('Case List')"), None), (looks("x", loose={"4": "it is the name of the design, no text"}), None),
    ({"commands": [{"step": 3, "op": "click", "args": {}}]}, None)])
def test_a_check_asks_for_the_words_of_the_testcase(recipe, missing):
    found = strict.problems(recipe, STEP)
    assert (f"the testcase says {missing}, but" in found[0]) if missing else found == []


def test_what_is_written_about_a_loose_check():
    assert strict.shape({"4": "it is the name of the design"}, STEP) == [] and strict.shape({"9": "it is the name of the design"}, STEP) and strict.shape({"4": "ok"}, STEP)
    assert "Looser than the testcase: because" in report_module.checked_by({"judged_by": "tool"}, "because")
