import copy
import json

import pytest

from oqa import home, session
from oqa.cli import main
from oqa.recipe import check, ops


@pytest.fixture
def session_id(started, tmp_path, capsys):
    """A session on the stored sample analysis, plus helpers to write recipes."""
    analysis_id, analysis = started
    target = tmp_path / "analysis.json"
    target.write_text(json.dumps(analysis, ensure_ascii=False), encoding="utf-8")
    assert main(["analyze", "submit", str(target), "--ws", "rtd"]) == 0
    capsys.readouterr()
    assert main(["--json", "start", "rtd", "--analysis", analysis_id]) == 0
    return json.loads(capsys.readouterr().out)["session"]


GOOD = {"format": "oqa.recipe/1", "case": "TC-SO-01",
        "commands": [
            {"id": "c1", "step": 1, "op": "menu", "args": {"path": "Bán hàng > Báo giá"}},
            {"id": "c2", "step": 1, "op": "expect.text", "args": {"text": "Báo giá"}},
            {"id": "c3", "step": 3, "op": "click", "args": {"name": "action_confirm"}},
            {"id": "c4", "step": 3, "op": "expect.field", "args": {"name": "state", "equals": "Đã xác nhận"}},
            {"id": "c5", "step": 3, "op": "shot", "args": {"caption": "Báo giá đã xác nhận"}}],
        "expected": [{"step": 1, "check": "c2"}, {"step": 3, "check": "c4"}]}


def write_recipe(session_id, recipe):
    folder, _, _ = session.load(session_id)
    home.write_json(folder / "recipes" / "TC-SO-01.json", recipe)


def run_check(session_id, capsys):
    code = main(["--json", "recipe", "check", session_id])
    return code, json.loads(capsys.readouterr().out)[0]


def test_start_freezes_the_analysis_and_lists_what_needs_a_recipe(session_id):
    folder, meta, analysis = session.load(session_id)
    assert meta["workspace"] == "rtd" and (meta["env"], meta["profile"]) == ("main", "admin")
    assert [c["id"] for c in analysis["cases"]] == ["TC-SO-01"] and (folder / "recipes").is_dir()


def test_start_needs_a_stored_analysis(ready_home, odoo, capsys):
    from oqa import workspace
    workspace.create("rtd", odoo.url, "demo", "admin", "secret")
    assert main(["start", "rtd", "--analysis", "a-none"]) == 2
    assert "does not exist" in capsys.readouterr().err


def test_a_good_recipe_passes_with_its_counts(session_id, capsys):
    write_recipe(session_id, GOOD)
    code, report = run_check(session_id, capsys)
    assert code == 0 and report["ok"] and report["commands"] == 5 and report["may_write"] == 2


def test_a_missing_recipe_file_is_reported(session_id, capsys):
    code, report = run_check(session_id, capsys)
    assert code == 2 and "no recipe file" in report["problems"][0]


def mutate(change):
    recipe = copy.deepcopy(GOOD)
    change(recipe)
    return recipe


BAD = {
    "unknown op": (lambda r: r["commands"][0].update(op="teleport"), "unknown operation"),
    "css selector as a field name": (lambda r: r["commands"][2]["args"].update(name="#btn .confirm"), "technical name"),
    "two fields in one set": (lambda r: r["commands"].insert(1, {"id": "s1", "step": 1, "op": "set", "args": {"values": {"a": 1, "b": 2}}}), "one field per command"),
    "ref to an unknown output": (lambda r: r["commands"].insert(1, {"id": "s1", "step": 1, "op": "set", "args": {"values": {"name": {"ref": "nope"}}}}), "earlier read command"),
    "assertion not listed": (lambda r: r.update(expected=[{"step": 3, "check": "c4"}]), "not listed in expected"),
    "step without an assertion": (lambda r: r.update(expected=[{"step": 1, "check": "c2"}]), "step 3: expected result"),
    "step number outside the case": (lambda r: r["commands"][0].update(step=2), "must be a step number of the case"),
    "duplicate id": (lambda r: r["commands"][1].update(id="c1"), "unique"),
    "unknown key": (lambda r: r["commands"][0].update(sleep=3), "keys must be"),
    "check of another step": (lambda r: r.update(expected=[{"step": 1, "check": "c4"}, {"step": 3, "check": "c2"}]), "same step"),
}


@pytest.mark.parametrize("name", BAD)
def test_bad_recipes_are_rejected_with_the_reason(name, session_id, capsys):
    change, message = BAD[name]
    write_recipe(session_id, mutate(change))
    code, report = run_check(session_id, capsys)
    assert code == 2 and any(message in p for p in report["problems"]), report["problems"]


def test_approve_records_the_digest_and_refuses_a_bad_recipe(session_id, capsys):
    write_recipe(session_id, mutate(BAD["duplicate id"][0]))
    assert main(["recipe", "approve", session_id]) == 2
    assert not (session.find(session_id) / "approval.json").exists()
    write_recipe(session_id, GOOD)
    assert main(["recipe", "approve", session_id]) == 0
    approval = home.read_json(session.find(session_id) / "approval.json")
    assert approval["digests"] == {"TC-SO-01": check.digest(GOOD)}


def test_digest_ignores_key_order_and_sees_any_change():
    reordered = {k: GOOD[k] for k in reversed(list(GOOD))}
    assert check.digest(reordered) == check.digest(GOOD)
    assert check.digest(mutate(lambda r: r["commands"][0]["args"].update(path="Kho"))) != check.digest(GOOD)


def test_navigation_may_write_but_assertions_and_reads_do_not():
    assert ops.may_write("menu", {}) and ops.may_write("click", {"name": "a"})
    assert not ops.may_write("expect.text", {}) and not ops.may_write("read", {}) and not ops.may_write("save", {"expect_error": True})
