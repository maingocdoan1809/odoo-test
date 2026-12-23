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
    """ops.OPS (what a recipe may say) and calls.CALLS (what it calls) are two views of one list; `read` is answered by the dispatcher itself, `look` by the engine."""
    from oqa.recipe import calls
    assert set(ops.OPS) - {"read", "look"} == set(calls.CALLS)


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
    assert "Scripts: 1 run to the end, 0 need the AI, 0 missing." in capsys.readouterr().out
    folder = session.create("rtd", analysis_id)
    assert home.read_json(folder / "recipes" / "TC-SO-01.json") == GOOD


def test_a_record_of_the_run_is_searched_before_the_list_is_checked():
    find = {"id": "s", "step": 1, "op": "search", "args": {"field": "name", "value": "A {run}"}}
    opened, archived = ({"id": "o", "step": 1, "op": "open", "args": {"action": "sale.x"}}, {"id": "f", "step": 1, "op": "filter", "args": {"label": "Archived"}})
    for args in ({"contains": ["A {run}"]}, {"absent": ["A {run}"]}):
        rows = {"id": "r", "step": 1, "op": "expect.rows", "args": args}
        assert "search for the record" in check._unsearched_rows([opened, archived, rows])[0]
        assert check._unsearched_rows([opened, find, archived, rows]) == []
        assert check._unsearched_rows([opened, find, {"id": "c", "step": 1, "op": "clear", "args": {}}, rows])


def test_an_unfinished_script_is_refused_and_a_step_left_to_the_ai_needs_its_reason(started, tmp_path, capsys):
    from oqa.dashboard import readmodel
    from oqa.recipe import prepare
    analysis_id, analysis = started
    draft, script = tmp_path / "a.json", prepare.drafts("rtd", analysis_id) / "TC-SO-01.json"
    home.write_json(draft, analysis)
    submit = lambda: (main(["analyze", "submit", str(draft), "--ws", "rtd"]), capsys.readouterr())
    code, said = submit()
    assert code == 2 and "no script for 1 ready cases: TC-SO-01" in said.err
    first = [c for c in GOOD["commands"] if c["step"] == 1]
    part = {**GOOD, "commands": first, "expected": [e for e in GOOD["expected"] if e["step"] == 1]}
    left = [str(s["n"]) for s in analysis["cases"][0]["steps"] if s["n"] > 1]
    for handoff, why in ((True, "finish the script"), ({left[0]: "look at the layout"}, f"step {left[1]}: script it"),
                         ({n: " " for n in left}, "the reason is empty"), ({**{n: "look" for n in left}, "1": "x"}, "already covers")):
        home.write_json(script, {**part, "handoff": handoff})
        code, said = submit()
        assert code == 2 and why in said.err
    home.write_json(script, {**part, "handoff": {n: "look at the layout" for n in left}})
    code, said = submit()
    assert code == 0 and "0 run to the end, 1 need the AI" in said.out and f"step {left[0]}: look at the layout" in said.out
    assert readmodel.analysis_detail("rtd", analysis_id)["scripts"] == {"TC-SO-01": {n: "look at the layout" for n in left}}
    home.write_json(script, GOOD)
    assert submit()[0] == 0 and readmodel.analysis_detail("rtd", analysis_id)["scripts"] == {"TC-SO-01": {}}


@pytest.mark.parametrize("op, args", [
    ("expect.columns", {"labels": ["Code", "Name"]}), ("expect.sorted", {"field": "sequence", "direction": "descending"}),
    ("expect.choices", {"source": "group", "contains": ["Code"], "unique": False}), ("expect.state", {"name": "code", "readonly": True}),
    ("expect.control", {"label": "Next", "enabled": False}), ("expect.page", {"first": 1, "last": 2, "total": {"ref": "c4"}}),
    ("expect.groups", {"counts": {"Manual": 5}}), ("expect.file", {"header": ["Code"], "rows": {"ref": "c4"}}), ("expect.file", {"rows": 0}), ("read.count", {}),
    ("expect.field", {"name": "price", "shown": "900"})])
def test_checks_of_whole_lists_are_accepted_by_the_recipe(op, args):
    ops.check_args(op, args)


@pytest.mark.parametrize("op, args", [
    ("expect.columns", {"labels": []}), ("expect.sorted", {"field": "x", "direction": "up"}), ("expect.choices", {"source": "menu", "contains": ["x"]}),
    ("expect.state", {"name": "code"}), ("expect.control", {"label": "Next"}), ("expect.groups", {"counts": ["x"]}), ("expect.file", {"rows": -1}), ("look", {"ask": " "}),
    ("expect.field", {"name": "price", "shown": 900}), ("expect.field", {"name": "price", "shown": "900", "equals": 900})])
def test_checks_that_compare_nothing_are_refused(op, args):
    with pytest.raises(ValueError):
        ops.check_args(op, args)


def test_a_count_read_from_the_list_can_be_used_by_a_later_check(session_id):
    case = session.load(session_id)[2]["cases"][0]
    counted = mutate(lambda r: r["commands"].insert(1, {"id": "total", "step": 1, "op": "read.count", "args": {}}))
    counted["commands"].insert(2, {"id": "file", "step": 1, "op": "expect.file", "args": {"rows": {"ref": "total"}}})
    counted["expected"].insert(0, {"step": 1, "check": "file"})
    assert check.problems(counted, case) == []


def cases(**sheets):
    return [{"id": f"{sheet}-{n}", "sheet": sheet} for sheet, count in sheets.items() for n in range(count)]


@pytest.mark.parametrize("sheets, sizes", [({"A": 0}, []), ({"A": 40}, [40]), ({"A": 20, "B": 15}, [35]), ({"A": 45, "B": 15}, [23, 37]),
                                           ({"A": 52, "B": 32, "C": 43}, [52, 32, 43]), ({"A": 300}, [100, 100, 100]), ({"A": 5, "B": 5, "C": 5, "D": 5}, [20])])
def test_writers_follow_the_amount_of_work_and_are_three_at_most(sheets, sizes):
    from oqa.recipe.split import split
    rows = cases(**sheets)
    groups = split(rows)
    assert sorted(map(len, groups)) == sorted(sizes)
    assert sorted(c["id"] for g in groups for c in g) == sorted(c["id"] for c in rows)
    assert len(split(rows, 0)) == min(1, len(rows)) and len(split(rows, 2)) <= 2                        # never more than the user allows


def test_sub_agents_are_used_only_when_the_user_allows_them(started, tmp_path, capsys):
    import copy
    _, analysis = started
    analysis["cases"] = [{**copy.deepcopy(analysis["cases"][0]), "id": f"TC-{n}", "sheet": f"S{n % 2}"} for n in range(90)]
    home.write_json(tmp_path / "big.json", analysis)
    split_it = ["analyze", "split", str(tmp_path / "big.json"), "--ws", "rtd"]
    assert main(split_it) == 0 and "no sub-agent: write them yourself" in capsys.readouterr().out
    assert main([*split_it, "--agents", "2"]) == 0 and "2 sub-agents" in capsys.readouterr().out


def test_expect_record_is_a_check_that_needs_no_search_before_it():
    ops.check_args("expect.record", {"text": "AUTO_TEST_{run} X", "exists": False, "filter": "Archived"})
    assert ops.is_assertion("expect.record", {}) and not ops.may_write("expect.record", {})
    with pytest.raises(ValueError, match="exists must be true or false"):
        ops.check_args("expect.record", {"text": "x", "exists": "no"})


@pytest.mark.parametrize("domain, fine", [([["active", "=", False]], True), (["|", ["active", "=", False], ["sequence", ">", 5]], True),
                                          ([], False), ("[('active', '=', False)]", False), ([["active", "="]], False)])
def test_the_domain_of_expect_record_is_a_list_of_conditions(domain, fine):
    args = {"text": "x", "domain": domain}
    if fine:
        ops.check_args("expect.record", args)
    else:
        with pytest.raises(ValueError, match="domain is an Odoo domain"):
            ops.check_args("expect.record", args)


@pytest.mark.parametrize("cleanup,wrong", [
    ([[{"op": "discard", "args": {}}]], ""), ("x", "list of lists"), ([[]], "list of lists"), ([[{"op": "discard"}]], "keys must be"),
    ([[{"op": "teleport", "args": {}}]], "unknown operation"), ([[{"op": "expect.text", "args": {"text": "a"}}]], "no checks"),
    ([[{"op": "row.open", "args": {"text": {"ref": "c1"}}}]], "no refs")])
def test_a_cleanup_is_checked_like_the_script(cleanup, wrong):
    from oqa.recipe import check
    found = check._cleanup_problems(cleanup)
    assert (wrong in found[0]) if wrong else found == []


def test_the_code_of_a_custom_screen_command_must_be_python():
    ops.check_args("playwright", {"code": "page.locator('a').click()", "why": "clear the filters"})
    assert ops.is_assertion("expect.playwright", {}) and not ops.is_assertion("playwright", {})
    with pytest.raises(ValueError):
        ops.check_args("expect.playwright", {"code": "page.(", "why": "broken code here"})
