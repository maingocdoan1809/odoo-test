"""Test data over RPC: real HTTP requests to a stand-in for Odoo that keeps records."""
import json

import pytest

from fake_database import FakeDatabase
from oqa import home, workspace
from oqa.cli import main
from oqa.errors import OqaError
from oqa.recipe.data import problems
from oqa.run.data import loader, lock, values, verify

SCOPE = "s1_TC1"
LIMIT = {"change": [{"model": "ir.config_parameter", "domain": [["key", "=", "limit"]], "values": {"value": "10"}}]}


@pytest.fixture
def db(ready_home):
    server = FakeDatabase({"ir.config_parameter": {5: {"key": "limit", "value": "17"}},
                           "ticket": {11: {"number": "N1"}, 12: {"number": "N2"}, 13: {"number": "N2"}, 14: {"number": "N4"}}})
    home.write_json(workspace.path("w"), {"name": "w", "envs": {"main": {"url": server.url, "db": "demo"}}, "profiles": {"admin": {"login": "admin"}}})
    workspace.set_secret("w/main/admin", "secret")
    yield server
    server.close()


@pytest.fixture
def odoo(db):
    return loader.Loader("w")


def ledgers(odoo):
    return odoo.ledger.scopes()


def test_records_are_created_with_external_ids_read_back_and_taken_back(odoo, db):
    data = {"records": [{"id": "sla", "model": "sla", "values": {"name": "main", "start": "2026-12-01 00:00"}},
                        {"id": "row", "model": "task", "values": {"parent": {"record": "sla"}, "name": "R{n}", "number": {"pick": "ticket", "field": "number", "unique": True}}, "count": 2}]}
    assert odoo.load(SCOPE, data)["made"] == 3
    tasks = list(db.table("task").values())
    assert db.table("sla")[101]["start"] == "2026-11-30 15:00:00"                                         # typed in Tokyo time, stored in UTC
    assert [t["name"] for t in tasks] == ["R0", "R1"] and {t["number"] for t in tasks} == {"N4", "N1"} and {t["parent"] for t in tasks} == {101}
    assert {r["name"] for r in db.table("ir.model.data").values()} == {f"{SCOPE}__sla_0", f"{SCOPE}__row_0", f"{SCOPE}__row_1"}
    shown = odoo.show(SCOPE, data, 1)["records"]
    assert shown[0] == {"count": 1, "seen": 1, "reused": 0, "stored": [{"id": 101, "name": "main", "values": {"name": "main", "start": "2026-12-01 00:00:00"}}]}
    assert shown[1]["count"] == 2 and [r["values"] for r in shown[1]["stored"]] == [{"parent": "main", "name": "R0", "number": "N4"}]
    assert odoo.has(SCOPE) and not odoo.has("s1_TC") and odoo.about["today"]
    assert odoo.unload(SCOPE) == [] and ledgers(odoo) == []
    assert not db.table("task") and not db.table("sla") and not db.table("ir.model.data") and len(db.table("ticket")) == 4


def test_a_field_one_record_does_not_name_keeps_the_default_of_odoo(odoo, db):
    odoo.load(SCOPE, {"records": [{"id": "a", "model": "task", "each": [{"name": "1"}, {"name": "2", "active": False}, {"name": "3"}]}]})
    assert [(t["name"], t["active"]) for t in db.table("task").values()] == [("1", True), ("2", False), ("3", True)]


def test_data_the_python_of_odoo_changes_is_refused_and_taken_back(odoo, db):
    db.logic["task"] = {"color": "blue"}
    with pytest.raises(OqaError, match="its own logic changed the test data: task 101 color: 'red' -> 'blue'"):
        odoo.load(SCOPE, {"records": [{"id": "a", "model": "task", "values": {"color": "red"}}]})
    assert not db.table("task")


def test_what_changed_after_loading_is_found(odoo, db):
    for ticket in (13, 14):
        db.table("ticket")[ticket]["active"] = False
    pick = {"pick": "ticket", "domain": [["active", "=", False]], "field": "number"}
    odoo.load(SCOPE, {"none": [{"model": "task", "domain": [["name", "=", "A"]]}],
                      "records": [{"id": "a", "model": "task", "count": 2, "values": {"name": "A", "start": "2026-12-01 09:00", "number": pick}}]})
    assert odoo.changes(SCOPE) == [] and odoo.changes("other") is None
    db.table("task")[101].update(name="B", write_uid=1)                                                   # a cron
    del db.table("task")[103]
    db.table("ticket")[14]["active"] = True                                                               # somebody works on the borrowed ticket
    other = db.make("task", {"name": "A"})
    changes = odoo.changes(SCOPE)
    assert [(c["model"], c["id"], c["field"], c["stored"], c["by"]) for c in changes] == [
        ("task", 101, "name", "B", 1), ("task", 103, "", "deleted", None), ("ticket", "N4", "number", "no longer", None), ("task", other, "", "new", False)]


@pytest.mark.parametrize("kind,asked,stored,equal", [
    ("float", 0.35, 0.35000000000000003, True), ("float", 0.354, 0.35, False), ("integer", "3", 3, True), ("char", None, False, True), ("char", " a", "a", True),
    ("html", "a", "<p>a</p>", True), ("many2many", [2, 1], [1, 2], True), ("boolean", True, False, False), ("many2one", 3, 4, False), ("integer", 5, False, False),
    ("datetime", "2026-12-01 00:00:00", "2026-12-01 00:00:00", True), ("selection", "completed", "paused", False)])
def test_what_counts_as_the_same_value(kind, asked, stored, equal):
    assert verify.same(kind, asked, stored) is equal


def test_a_changed_record_gets_its_old_value_back(odoo, db):
    odoo.load(SCOPE, LIMIT)
    odoo.load(SCOPE, LIMIT)                                                                               # again: the old value is still the first one
    assert db.table("ir.config_parameter")[5]["value"] == "10"
    stored = odoo.show(SCOPE, LIMIT, 5)["change"][0]["stored"][0]
    assert stored["before"] == {"value": "17"} and stored["values"] == {"value": "10"}
    odoo.unload(SCOPE)
    assert db.table("ir.config_parameter")[5]["value"] == "17"


@pytest.mark.parametrize("data,reason", [
    ({"none": [{"model": "ticket", "domain": [["number", "=", "N2"]], "hide": {"name": "x"}}]}, "2 record.s. of ticket are still in"),
    ({"records": [{"id": "a", "model": "task", "values": {"nothing": 1}}]}, "no field nothing"),
    ({"records": [{"id": "a", "model": "task", "count": 3, "values": {"number": {"pick": "ticket", "field": "number", "unique": True}}}]}, "not enough"),
    ({"change": [{"model": "ticket", "domain": [["number", "=", "N2"]], "values": {"name": "x"}}]}, "exactly one"),
    ({"records": [{"id": "a", "model": "task", "values": {"name": "fine"}}, {"id": "b", "model": "task", "values": {"name": "explode"}}]}, "refused this record")])
def test_data_is_loaded_completely_or_not_at_all(odoo, db, data, reason):
    with pytest.raises(OqaError, match=reason):
        odoo.load(SCOPE, {**LIMIT, **data} if "change" not in data else data)
    assert not db.table("task") and not db.table("ir.model.data") and db.table("ir.config_parameter")[5]["value"] == "17" and ledgers(odoo) == []


@pytest.mark.parametrize("right,said", [("create", "create task"), ("unlink", "delete task")])
def test_nothing_is_made_when_the_account_could_not_make_or_remove_it(odoo, db, right, said):
    db.denied |= {("task", right), ("ir.actions.server", "create")}
    with pytest.raises(OqaError, match=f"admin has no right to {said}"):
        odoo.load(SCOPE, {"records": [{"id": "s", "model": "sla"}, {"id": "a", "model": "task"}]})
    assert not any(method in ("load", "write", "unlink") for _, method in db.calls)


def test_what_odoo_computes_is_never_given(odoo, db):
    with pytest.raises(OqaError, match="Odoo computes task.late itself.*computed from: start"):
        odoo.load(SCOPE, {"records": [{"id": "a", "model": "task", "each": [{"name": "x"}, {"late": True}]}]})
    assert not db.table("task")
    assert odoo.load(SCOPE, {"records": [{"id": "a", "model": "task", "values": {"total": 2}}]})["made"] == 1          # users may type over this one


@pytest.mark.parametrize("have,made", [(0, 81), (81, 0), (95, 66)])
def test_a_list_is_filled_to_just_over_a_full_page(odoo, have, made):
    odoo.load("s1_real", {"records": [{"id": "a", "model": "task", "count": have}]} if have else {"none": [{"model": "none", "domain": []}]})
    assert odoo.load(SCOPE, {"fill": [{"model": "task", "domain": [], "values": {}, "page": 80, "over": 1}]})["made"] == made


def test_records_whose_answer_got_lost_are_found_by_their_external_id(odoo, db):
    db.lose = 1
    with pytest.raises(OqaError, match="got lost"):
        odoo.load(SCOPE, {"records": [{"id": "a", "model": "task", "count": 3}]})
    assert not db.table("task") and not db.table("ir.model.data")


def test_the_next_run_cleans_up_after_one_that_died(odoo, db):
    odoo.load(SCOPE, {"records": [{"id": "a", "model": "task"}], **LIMIT})
    after = loader.Loader("w")
    assert after.sweep() == {"found": 2, "left": [], "others": 0}
    assert not db.table("task") and db.table("ir.config_parameter")[5]["value"] == "17"


def test_an_account_that_may_not_read_external_ids_still_cleans_up(odoo, db):
    db.denied.add(("ir.model.data", "read"))
    odoo.load(SCOPE, {"records": [{"id": "a", "model": "task", "count": 2}]})
    assert loader.Loader("w").sweep()["found"] == 2 and not db.table("task")


def test_test_data_of_another_computer_is_counted_and_never_removed(odoo, db):
    other = db.make("task", {"name": "theirs"})
    db.make("ir.model.data", {"module": "__oqa__", "name": "s9_TC1__a_0", "model": "task", "res_id": other})
    odoo.load(SCOPE, {"records": [{"id": "a", "model": "task"}]})
    assert loader.Loader("w").sweep() == {"found": 1, "left": [], "others": 1}
    assert list(db.table("task")) == [other]


def test_data_under_a_screen_the_ai_works_on_stays(odoo, db):
    odoo.load(SCOPE, {"records": [{"id": "a", "model": "task"}]})
    after = loader.Loader("w", keep=[SCOPE])
    assert after.sweep() == {"found": 0, "left": [], "others": 0} and after.has(SCOPE)
    after.unload(SCOPE)
    assert not db.table("task")


def test_a_record_odoo_does_not_delete_is_named_and_tried_again(odoo, db):
    odoo.load(SCOPE, {"records": [{"id": "a", "model": "task", "each": [{"color": "red"}, {"color": "stuck"}, {"color": "blue"}]}]})
    assert odoo.unload(SCOPE) == ["task 103"]
    assert list(db.table("task")) == [103] and len(db.table("ir.model.data")) == 1
    db.table("task")[103]["color"] = "red"
    assert loader.Loader("w").sweep() == {"found": 1, "left": [], "others": 0} and not db.table("task")


def test_an_odoo_that_does_not_answer_is_no_refusal(odoo, db):
    odoo.load(SCOPE, {"records": [{"id": "a", "model": "task"}]})
    db.close()
    with pytest.raises(OqaError, match="does not answer"):
        odoo.unload(SCOPE)
    assert ledgers(odoo) == [SCOPE]                                                                       # the next run knows what is still there
    db.close = lambda: None


def test_the_main_account_prepares_the_data_and_the_tested_one_borrows(db):
    data = home.read_json(workspace.path("w"))
    home.write_json(workspace.path("w"), {**data, "profiles": {**data["profiles"], "clerk": {"login": "admin"}}})
    workspace.set_secret("w/main/clerk", "secret")
    odoo = loader.Loader("w", profile="clerk").open()
    assert odoo.setup is not odoo.viewer and odoo.setup.login_name == "admin"


def test_clean_command(odoo, db, capsys):
    odoo.load(SCOPE, {"records": [{"id": "a", "model": "task"}]})
    with lock.hold(odoo.url, odoo.db, "s-7"):
        assert main(["workspace", "clean", "w"]) != 0
    assert db.table("task")
    capsys.readouterr()
    assert main(["--json", "workspace", "clean", "w"]) == 0
    assert json.loads(capsys.readouterr().out)["found"] == 1 and not db.table("task")


def test_times_and_cells():
    tokyo = values.zone("Asia/Tokyo")
    assert values.from_utc(values.to_utc("2026-12-01", tokyo), tokyo) == "2026-12-01 00:00:00" and values.zone(False) is values.zone("UTC")
    assert [values.cell(v) for v in (None, False, True, 0, 1.5, [3, 4], "x")] == ["", "", "1", "0", "1.5", "3,4", "x"]
    with pytest.raises(OqaError, match="not a date and time"):
        values.to_utc("tomorrow", tokyo)


DATA = {"records": [{"id": "a", "model": "task", "count": 2, "values": {"name": "A"}}], **LIMIT}


def test_without_the_right_a_temporary_server_action_does_it(odoo, db):
    db.denied |= {("task", right) for right in ("create", "unlink", "read")}
    assert odoo.load(SCOPE, DATA)["made"] == 2
    action, = db.table("ir.actions.server").values()
    assert "env.uid != 2" in action["code"] and compile(action["code"], "action", "exec")
    shown = odoo.show(SCOPE, DATA, 1)["records"][0]
    assert (shown["count"], shown["seen"]) == (2, 0) and odoo.changes(SCOPE) == []
    assert odoo.unload(SCOPE) == [] and not db.table("task")
    odoo.close()
    assert not db.table("ir.actions.server") and odoo.ledger.action is None


def test_with_the_right_there_is_no_server_action(odoo, db):
    odoo.load(SCOPE, DATA)
    odoo.close()
    assert not db.table("ir.actions.server")


def test_the_action_and_the_data_of_a_dead_run_are_removed(odoo, db):
    db.denied |= {("task", "create"), ("task", "unlink")}
    odoo.load(SCOPE, DATA)
    after = loader.Loader("w")
    assert after.sweep()["found"] == 3 and not db.table("task")
    after.close()
    assert not db.table("ir.actions.server")


def test_a_value_somebody_else_wrote_meanwhile_stays(odoo, db):
    odoo.load(SCOPE, LIMIT)
    db.table("ir.config_parameter")[5]["value"] = "99"
    assert odoo.unload(SCOPE) == ["ir.config_parameter 5 (somebody else changed it meanwhile, so it stays)"]
    assert db.table("ir.config_parameter") == {5: {"key": "limit", "value": "99"}} and ledgers(odoo) == []


def test_a_record_that_work_of_others_hangs_on_is_not_deleted(odoo, db):
    db.rows["ir.model.fields"] = {1: {"relation": "task", "ttype": "many2one", "store": True, "on_delete": "cascade", "model": "note", "name": "parent"}}
    odoo.load(SCOPE, {"records": [{"id": "a", "model": "task", "count": 2}]})
    db.rows["note"] = {1: {"parent": 101, "create_uid": 8}, 2: {"parent": 103, "create_uid": 2}}                 # 2 is the tested account
    db.rows["sla"] = {101: {"name": "x"}, 103: {"name": "y"}}
    assert odoo.unload(SCOPE) == ["task 101"] and list(db.table("task")) == [101]


def test_what_another_computer_never_took_back_is_removed_after_three_days(odoo, db, monkeypatch):
    odoo.load(SCOPE, DATA)
    odoo.ledger.forget(SCOPE)                                                                             # as seen from another computer
    for row in db.table("ir.model.data").values():
        row["create_date"] = "2020-01-01 00:00:00"
    assert loader.Loader("w").sweep() == {"found": 3, "left": [], "others": 0}
    assert not db.table("task") and db.table("ir.config_parameter") == {5: {"key": "limit", "value": "17"}}


def test_a_difference_the_case_does_not_depend_on_is_fine(odoo, db):
    db.logic["task"] = {"color": "blue"}
    assert odoo.load(SCOPE, {"may_differ": ["color"], "records": [{"id": "a", "model": "task", "values": {"name": "A", "color": "red"}}]})["made"] == 1


def test_a_model_that_is_only_archived_is_told_and_not_tried_forever(odoo, db):
    db.archives.add("task")
    data = {"records": [{"id": "a", "model": "task"}]}
    odoo.load(SCOPE, data)
    assert odoo.load(SCOPE, data)["made"] == 1                                                          # what is archived does not stand in the way
    assert odoo.unload(SCOPE) == ["task 103 (Odoo never deletes this model, it is only archived)"]
    assert ledgers(odoo) == [] and not db.table("ir.model.data") and [t["active"] for t in db.table("task").values()] == [False, False]


def ask(model="ticket", **values):
    return {"records": [{"id": "a", "model": model, "values": values}]}


def test_existing_records_that_fit_are_used_and_only_the_missing_are_created(odoo, db):
    db.rows["task"] = {1: {"name": "A", "color": "red"}, 2: {"name": "A", "color": "blue"}, 3: {"name": "A", "color": "red", "active": False}}
    data = {"records": [{"id": "a", "model": "task", "count": 3, "values": {"name": "A", "color": "red", "number": "AUTO_TEST_{n}"}},
                        {"id": "b", "model": "note", "values": {"name": {"record": "a", "field": "name"}}}]}
    done = odoo.load(SCOPE, data, free=[["number"], []])
    assert done == {"made": 3, "again": 0, "reused": 1, "hidden": 0}                                                  # 3 is archived and real: it stays so
    shown = odoo.show(SCOPE, data, 5)["records"][0]
    assert shown["count"] == 3 and shown["reused"] == 1 and shown["stored"][0]["id"] == 1 and db.table("task")[3]["active"] is False
    assert odoo.unload(SCOPE) == [] and sorted(db.table("task")) == [1, 2, 3] and db.table("task")[1] == {"name": "A", "color": "red"}


def test_a_label_the_case_looks_for_must_be_there(odoo, db):
    db.rows["task"] = {1: {"name": "A", "number": "7"}}
    assert odoo.load(SCOPE, ask("task", name="A", number="AUTO_TEST_1"))["reused"] == 0
    assert odoo.load(SCOPE, ask("task", name="A", number="AUTO_TEST_1"), free=[["number"]])["reused"] == 1


def test_a_case_that_writes_gets_records_of_its_own(odoo, db):
    db.rows["task"] = {1: {"name": "A"}}
    assert odoo.load(SCOPE, ask("task", name="A"), reuse=False)["made"] == 1
    data = ask("task", name="A")
    data["records"][0]["reuse"] = False
    assert odoo.load(SCOPE, data)["made"] == 1


def test_a_test_record_that_could_only_be_archived_is_used_again(odoo, db):
    db.archives.add("task")
    db.rows["task"] = {1: {"name": "AUTO_TEST_1", "color": "red", "active": False}}                       # not made by this computer: nobody knows what it holds
    for color, made, again in (("red", 1, 0), ("red", 0, 1), ("blue", 0, 1)):
        done = loader.Loader("w").load(SCOPE, ask("task", name="AUTO_TEST_1", color=color))
        assert (done["made"], done["again"]) == (made, again)
        assert [(i, t["color"]) for i, t in db.table("task").items() if t["active"]] == [(101, color)]
        assert loader.Loader("w").sweep()["found"] == 1 and not any(t["active"] for t in db.table("task").values())
    assert sorted(db.table("task")) == [1, 101] and not db.table("ir.model.data")


def test_an_archived_test_record_is_not_used_when_something_of_its_last_use_would_stay(odoo, db):
    db.archives.add("task")
    odoo.load(SCOPE, ask("task", name="AUTO_TEST_1", color="red"))
    odoo.unload(SCOPE)
    assert odoo.load(SCOPE, ask("task", name="AUTO_TEST_2"))["made"] == 1                                 # its color would still be red
    odoo.unload(SCOPE)
    assert odoo.load(SCOPE, ask("task", name="AUTO_TEST_3", color=False))["again"] == 1
    assert [t["name"] for t in db.table("task").values() if t["active"]] == ["AUTO_TEST_3"]


def test_of_test_records_with_one_name_only_the_newest_is_used_again(odoo, db):
    db.archives.add("task")
    odoo.load(SCOPE, ask("task", name="AUTO_TEST_1"))
    odoo.unload(SCOPE)
    newer = db.make("task", {"name": "AUTO_TEST_1", "active": False})                                     # of another computer
    assert odoo.load(SCOPE, ask("task", name="AUTO_TEST_1"))["made"] == 1
    assert max(db.table("task")) > newer and db.table("task")[max(db.table("task"))]["active"]


def test_test_data_of_another_run_is_not_used(odoo, db):
    other = db.make("task", {"name": "A"})
    db.make("ir.model.data", {"module": "__oqa__", "name": "s9_TC1__a_0", "model": "task", "res_id": other})
    assert odoo.load(SCOPE, ask("task", name="A"))["reused"] == 0


def test_a_record_with_a_borrowed_value_fits_when_the_pick_allows_it(odoo, db):
    db.rows["task"] = {1: {"name": "A", "number": "N2"}, 2: {"name": "A", "number": "N9"}, 3: {"name": "A", "number": "N1"}}
    data = {"records": [{"id": "a", "model": "task", "count": 2, "values": {"name": "A", "number": {"pick": "ticket", "field": "number", "unique": True}}}]}
    assert odoo.load(SCOPE, data) == {"made": 1, "again": 0, "reused": 1, "hidden": 0}                                # N2 is there twice, N9 is no ticket
    assert db.table("task")[101]["number"] == "N4"                                                        # and N1 is taken


def test_records_too_many_are_hidden_and_come_back(odoo, db):
    db.rows["task"] = {1: {"name": "A", "color": "red"}, 2: {"name": "A", "color": "blue"}, 3: {"name": "A"}, 4: {"name": "B"}}
    before = json.dumps(db.rows["task"])
    data = {"none": [{"model": "task", "domain": [["name", "=", "A"]]}], **ask("task", name="A", color="red")}
    assert odoo.load(SCOPE, data) == {"made": 0, "again": 0, "reused": 1, "hidden": 2} and odoo.changes(SCOPE) == []
    assert [i for i, t in db.table("task").items() if t.get("active", True)] == [1, 4] and odoo.show(SCOPE, data, 5)["hidden"] == {"task": 2}
    db.table("task")[2]["active"] = True                                                                  # somebody, or a sync, brings it back
    assert [(c["id"], c["field"]) for c in odoo.changes(SCOPE)] == [(2, "active")]
    db.table("task")[2]["active"] = False
    odoo.unload(SCOPE)
    assert [i for i, t in db.table("task").items() if t.get("active", True)] == [1, 2, 3, 4] and set(json.loads(before)) == {str(i) for i in db.table("task")}


def test_hidden_records_come_back_after_a_dead_run_also_from_another_computer(odoo, db):
    db.rows["task"] = {1: {"name": "A"}, 2: {"name": "A"}}
    data = {"none": [{"model": "task", "domain": [["name", "=", "A"]]}], **ask("task", name="B")}
    odoo.load(SCOPE, data)
    loader.Loader("w").sweep()
    assert all(t["active"] for t in db.table("task").values()) and sorted(db.table("task")) == [1, 2]
    odoo.load(SCOPE, data)
    odoo.ledger.forget(SCOPE)
    for row in db.table("ir.model.data").values():
        row["create_date"] = "2020-01-01 00:00:00"
    loader.Loader("w").sweep()
    assert all(t["active"] for t in db.table("task").values()) and sorted(db.table("task")) == [1, 2]


def test_what_takes_a_record_out_of_the_range_can_be_said(odoo, db):
    db.rows["task"] = {1: {"name": "A", "color": "red"}}
    data = {"none": [{"model": "task", "domain": [["name", "=", "A"], ["color", "=", "red"]], "hide": {"color": "grey"}}], **ask("task", name="C")}
    assert odoo.load(SCOPE, data)["hidden"] == 1 and db.table("task")[1]["color"] == "grey"
    odoo.unload(SCOPE)
    assert db.table("task") == {1: {"name": "A", "color": "red"}}


def test_a_range_too_wide_changes_nothing(odoo, db, monkeypatch):
    monkeypatch.setattr(loader, "HIDE_MOST", 1)
    db.rows["task"] = {1: {"name": "A"}, 2: {"name": "A"}}
    with pytest.raises(OqaError, match="more than 1 real record.*Narrow the domain"):
        odoo.load(SCOPE, {"none": [{"model": "task", "domain": [["name", "=", "A"]]}], **ask("task", name="B")})
    assert not any(method in ("load", "write", "unlink") for _, method in db.calls)


def test_records_are_as_new_as_if_they_were_created_one_after_the_other(odoo, db):
    """A screen shows the older of two equal records: the first of the script has to be the older one."""
    db.archives.add("task")
    def rows(*names):
        return {"records": [{"id": f"t{n}", "model": "task", "values": {"name": f"AUTO_TEST_{n}"}} for n in names]}
    def ids(*names):
        odoo.load(SCOPE, rows(*names))
        made = [odoo.work[SCOPE][0].made[f"t{n}"][1][0] for n in names]
        odoo.unload(SCOPE)
        assert made == sorted(made)
        return made
    first = ids(18)
    second = ids(1, 8, 18)
    assert second[2] > first[0] and ids(1, 8, 18) == second and ids(1, 18) == [second[0], second[2]]
    assert len(db.table("task")) == 3                                                                     # the first one serves as 1 later


def test_an_existing_record_older_than_the_one_before_it_is_not_used(odoo, db):
    db.rows["task"] = {1: {"name": "B"}, 2: {"name": "A"}, 3: {"name": "A"}}
    data = {"none": [{"model": "task", "domain": [["name", "in", ["A", "B"]]]}],
            "records": [{"id": "a", "model": "task", "count": 2, "values": {"name": "A"}}, {"id": "b", "model": "task", "values": {"name": "B"}}]}
    assert odoo.load(SCOPE, data) == {"made": 1, "again": 0, "reused": 2, "hidden": 1}
    assert odoo.work[SCOPE][0].made["a"][1] == [2, 3] and odoo.work[SCOPE][0].made["b"][1][0] > 100


def test_times_in_a_domain_are_in_the_zone_of_the_user_too(odoo, db):
    """The first hours of the month in Tokyo are still the month before in UTC."""
    db.rows["task"] = {1: {"name": "in", "start": "2026-08-31 15:00:00"}, 2: {"name": "out", "start": "2026-08-31 14:59:59"}, 3: {"name": "out", "start": "2026-09-30 15:00:00"}}
    month = [["start", ">=", "2026-09-01"], ["start", "<", "2026-10-01 00:00"]]
    assert odoo.load(SCOPE, {"none": [{"model": "task", "domain": month}], **ask("task", name="A", start="2026-09-01 00:00")})["hidden"] == 1
    assert [t["name"] for t in db.table("task").values() if not t.get("active", True)] == ["in"] and odoo.changes(SCOPE) == []
    work = odoo.work[SCOPE][0]
    pick = {"pick": "task", "domain": [["parent.start", "=", "2026-09-01 09:00"], "|", ["name", "=", "2026-09-01"]]}
    assert work.in_utc({"values": {"x": pick}})["values"]["x"]["domain"] == [["parent.start", "=", "2026-09-01 00:00:00"], "|", ["name", "=", "2026-09-01"]]


def test_a_readonly_field_of_a_reused_test_record_is_written(odoo, db):
    db.archives.add("task")
    db.kept_by_import.add("lead")
    for lead in ("60", "150"):
        odoo.load(SCOPE, {"records": [{"id": "a", "model": "task", "values": {"name": "AUTO_TEST_1", "lead": lead}}]})
        assert [t["lead"] for t in db.table("task").values()] == [lead]
        odoo.unload(SCOPE)


def test_after_writes_again_what_create_overwrote(odoo, db):
    db.logic["task"] = {"color": "blue"}                                                                  # create() computes its own value
    data = {"records": [{"id": "a", "model": "task", "count": 2, "values": {"name": "T{n}", "color": "red"}, "after": ["color"]}]}
    assert odoo.load(SCOPE, data)["made"] == 2
    assert [t["color"] for t in db.table("task").values()] == ["red", "red"]
    assert odoo.unload(SCOPE) == [] and not db.table("task")


def test_after_names_only_fields_the_record_writes():
    record = {"id": "a", "model": "task", "values": {"name": "x"}, "after": ["color"]}
    assert problems({"records": [record]}) == ["data.records 1: after names a field that values does not write"]
