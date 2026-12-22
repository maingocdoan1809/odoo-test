import copy
import json

import pytest

from oqa import home, session
from oqa.cli import main
from oqa.recipe import check, ops
from recipes import GOOD


def write_recipe(session_id, recipe):
    folder, _, _ = session.load(session_id)
    home.write_json(folder / "recipes" / "TC-SO-01.json", recipe)


def run_check(session_id, capsys):
    code = main(["--json", "recipe", "check", session_id, "--offline"])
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
    assert code == 0 and report["ok"] and report["commands"] == 8 and report["may_write"] == 4


def test_a_missing_recipe_file_is_reported(session_id, capsys):
    code, report = run_check(session_id, capsys)
    assert code == 2 and "no recipe file" in report["problems"][0]


def test_start_seeds_a_checked_opening_only_for_a_known_screen(started, session_id):
    from oqa.odoo import sitemap
    row = {"menu": "Bán hàng/Báo giá", "xmlid": "sale.action_quotations"}
    home.write_json(sitemap.file("rtd", "main", "admin"), {"actions": [row]})
    folder = session.create("rtd", started[0])
    script = home.read_json(folder / "recipes/TC-SO-01.json")
    assert script["handoff"] and script["commands"][0]["args"] == {"action": row["xmlid"]}
    assert main(["recipe", "approve", folder.name, "--offline"]) == 0
    home.write_json(sitemap.file("rtd", "main", "admin"), {"actions": [row, {**row, "xmlid": "sale.other"}]})
    assert not (session.create("rtd", started[0]) / "recipes/TC-SO-01.json").exists()


def test_handoff_cannot_jump_past_an_unchecked_expectation(session_id):
    case = session.load(session_id)[2]["cases"][0]
    recipe = {**GOOD, "commands": [GOOD["commands"][0], GOOD["commands"][2]], "expected": [], "handoff": True}
    assert any("step 1: expected" in p for p in check.problems(recipe, case))
    assert check.problems({**GOOD, "handoff": "true"}, case)


def test_entry_action_only_seeds_a_screen_in_the_selected_profiles_sitemap(session_id):
    from oqa.recipe.prepare import opening
    case = session.load(session_id)[2]["cases"][0]
    case["entry_action"] = "sale.action_quotations"
    assert opening(case, [{"xmlid": "sale.other"}]) is None
    assert opening(case, [{"xmlid": case["entry_action"]}])["commands"][0]["op"] == "open"


def mutate(change):
    recipe = copy.deepcopy(GOOD)
    change(recipe)
    return recipe


BAD = {
    "unknown op": (lambda r: r["commands"][0].update(op="teleport"), "unknown operation"),
    "css selector as a field name": (lambda r: r["commands"][5]["args"].update(name="#btn .confirm"), "technical name"),
    "two fields in one set": (lambda r: r["commands"].insert(1, {"id": "s1", "step": 1, "op": "set", "args": {"values": {"a": 1, "b": 2}}}), "one field per command"),
    "ref to an unknown output": (lambda r: r["commands"].insert(1, {"id": "s1", "step": 1, "op": "set", "args": {"values": {"name": {"ref": "nope"}}}}), "earlier read command"),
    "assertion not listed": (lambda r: r.update(expected=[{"step": 3, "check": "c4"}]), "not listed in expected"),
    "step without an assertion": (lambda r: r.update(expected=[{"step": 1, "check": "c2"}]), "step 3: expected result"),
    "step number outside the case": (lambda r: r["commands"][0].update(step=4), "must be a step number of the case"),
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
    assert main(["recipe", "approve", session_id, "--offline"]) == 2
    assert not (session.find(session_id) / "approval.json").exists()
    write_recipe(session_id, GOOD)
    assert main(["recipe", "approve", session_id, "--offline"]) == 0
    approval = home.read_json(session.find(session_id) / "approval.json")
    assert approval["digests"] == {"TC-SO-01": check.digest(GOOD)}


def test_digest_ignores_key_order_and_sees_any_change():
    reordered = {k: GOOD[k] for k in reversed(list(GOOD))}
    assert check.digest(reordered) == check.digest(GOOD)
    assert check.digest(mutate(lambda r: r["commands"][0]["args"].update(path="Kho"))) != check.digest(GOOD)


def test_navigation_may_write_but_assertions_and_reads_do_not():
    assert ops.may_write("menu", {}) and ops.may_write("click", {"name": "a"})
    assert not ops.may_write("expect.text", {}) and not ops.may_write("read", {}) and not ops.may_write("save", {"expect_error": True})


def test_every_recipe_operation_has_a_ui_call_and_the_other_way_round():
    """ops.OPS (what a recipe may say) and calls.CALLS (what it calls) are two views of one list; `read` is answered by the dispatcher itself."""
    from oqa.recipe import calls
    assert set(ops.OPS) - {"read"} == set(calls.CALLS)


def test_the_new_operations_check_their_arguments():
    from oqa.recipe import calls
    ops.check_args("dialog.choose_many", {"texts": ["PRB1", "PRB2"]})
    ops.check_args("upload", {"name": "attachment_ids", "file": "/tmp/a.txt"})
    ops.check_args("chatter.note", {"text": "hello"})
    for op, args in (("dialog.choose_many", {"texts": []}), ("upload", {"name": "attachment_ids"})):
        with pytest.raises(ValueError):
            ops.check_args(op, args)
    with pytest.raises(ValueError, match="absolute path"):
        calls.call_for("upload", {"name": "attachment_ids", "file": "relative.txt"})
    with pytest.raises(ValueError, match="list of record texts"):
        calls.call_for("dialog.choose_many", {"texts": "PRB1"})


def test_file_checks_need_a_list_of_texts_or_a_count():
    ops.check_args("expect.file", {"count": 2})
    ops.check_args("expect.file", {"contains": ["A"], "absent": ["B"]})
    for args in ({}, {"contains": "A"}, {"split": [1]}):
        with pytest.raises(ValueError):
            ops.check_args("expect.file", args)


def test_a_tag_field_takes_a_list_of_names():
    ops.check_args("line.add", {"field": "attribute_line_ids", "values": {"value_ids": ["Đỏ", "Xanh"]}})
    for tags in ([], [""], [1]):
        with pytest.raises(ValueError, match="list of tag names"):
            ops.check_args("set", {"values": {"category_id": tags}})


def test_scripts_written_during_analysis_are_checked_and_start_the_session(started, tmp_path, capsys):
    from oqa.recipe import prepare
    analysis_id, analysis = started
    draft = tmp_path / "with-script.json"
    home.write_json(draft, analysis)
    script = prepare.drafts("rtd", analysis_id) / "TC-SO-01.json"
    home.write_json(script, mutate(lambda r: r["commands"][0].update(op="teleport")))
    assert main(["analyze", "submit", str(draft), "--ws", "rtd"]) == 2
    assert "unknown operation" in capsys.readouterr().err
    home.write_json(script, GOOD)
    assert main(["analyze", "submit", str(draft), "--ws", "rtd"]) == 0
    assert "Scripts: 1 of 1 ready cases." in capsys.readouterr().out
    folder = session.create("rtd", analysis_id)
    assert home.read_json(folder / "recipes" / "TC-SO-01.json") == GOOD
