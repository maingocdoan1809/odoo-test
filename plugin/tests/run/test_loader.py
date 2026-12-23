"""Through a real process and socket, with a stand-in for `odoo shell`."""
import json
import os
import sys
from pathlib import Path

import pytest

from oqa import home, workspace
from oqa.run.data import loader
from oqa.errors import OqaError

SHELL = Path(__file__).parents[1] / "support" / "fake_shell.py"
SCOPE = "s1_TC1"


@pytest.fixture
def odoo_store(ready_home, tmp_path, monkeypatch):
    """A workspace whose shell is the stand-in, over a database with one user, one parameter and three tickets."""
    store = tmp_path / "store.json"
    monkeypatch.setenv("FAKE_ODOO_STORE", str(store))
    monkeypatch.setattr(workspace, "database_uuid", lambda *_: "uuid-1")
    store.write_text(json.dumps({"next": 100, "rows": {
        "res.users": {"2": {"login": "admin", "tz": "Asia/Tokyo"}}, "ir.config_parameter": {"5": {"key": "limit", "value": "17"}},
        "ticket": {"11": {"number": "N1"}, "12": {"number": "N2"}, "13": {"number": "N2"}, "14": {"number": "N4"}}}}), encoding="utf-8")
    home.write_json(workspace.path("w"), {"name": "w", "envs": {"main": {"url": "http://localhost:8069", "db": "demo"}}, "profiles": {"admin": {"login": "admin"}},
                                          "odoo_shell": {"python": sys.executable, "odoo_bin": str(SHELL), "conf": "odoo.conf"}})
    return lambda model: json.loads(store.read_text(encoding="utf-8"))["rows"].get(model, {})


@pytest.fixture
def shell(odoo_store):
    made = loader.Loader("w")
    yield made
    made.close()


def test_records_are_created_with_external_ids_and_taken_back(shell, odoo_store):
    data = {"records": [{"id": "sla", "model": "sla", "values": {"name": "main", "start": "2026-12-01 00:00"}},
                        {"id": "row", "model": "task", "values": {"parent": {"record": "sla"}, "name": "R{n}", "number": {"pick": "ticket", "field": "number", "unique": True}}, "count": 2}]}
    assert shell.load(SCOPE, data) == {"made": 3}
    tasks = list(odoo_store("task").values())
    assert odoo_store("sla")["101"]["start"] == "2026-11-30 15:00:00"                                     # typed in Tokyo time, stored in UTC
    assert [t["name"] for t in tasks] == ["R0", "R1"] and {t["number"] for t in tasks} == {"N4", "N1"} and {t["parent"] for t in tasks} == {101}
    assert {r["name"] for r in odoo_store("ir.model.data").values()} == {f"{SCOPE}__sla_0", f"{SCOPE}__row_0", f"{SCOPE}__row_1"}
    assert shell.has(SCOPE) and not shell.has("s1_TC") and shell.about["today"]
    assert shell.unload(SCOPE) == []
    assert not odoo_store("task") and not odoo_store("sla") and not odoo_store("ir.model.data") and len(odoo_store("ticket")) == 4


def test_a_changed_record_gets_its_old_value_back(shell, odoo_store):
    change = {"change": [{"model": "ir.config_parameter", "domain": [["key", "=", "limit"]], "values": {"value": "10"}}]}
    shell.load(SCOPE, change)
    assert odoo_store("ir.config_parameter")["5"]["value"] == "10"
    shell.load(SCOPE, change)                                                                             # again: the old value is still the first one
    shell.unload(SCOPE)
    assert odoo_store("ir.config_parameter")["5"]["value"] == "17"


@pytest.mark.parametrize("data,reason", [
    ({"none": [{"model": "ticket", "domain": [["number", "=", "N2"]]}]}, "2 real record"),
    ({"records": [{"id": "a", "model": "task", "values": {"nothing": 1}}]}, "no field nothing"),
    ({"records": [{"id": "a", "model": "task", "count": 3, "values": {"number": {"pick": "ticket", "field": "number", "unique": True}}}]}, "not enough"),
    ({"change": [{"model": "ticket", "domain": [["number", "=", "N2"]], "values": {"name": "x"}}]}, "exactly one"),
    ({"records": [{"id": "a", "model": "task", "values": {"name": "fine"}}, {"id": "b", "model": "task", "values": {"name": "explode"}}]}, "refused this record")])
def test_data_is_loaded_completely_or_not_at_all(shell, odoo_store, data, reason):
    with pytest.raises(OqaError, match=reason):
        shell.load(SCOPE, data)
    assert not odoo_store("task") and not odoo_store("ir.model.data")
    assert shell.load(SCOPE, {"records": [{"id": "a", "model": "task"}]}) == {"made": 1}                  # the shell goes on


@pytest.mark.parametrize("have,made", [(0, 81), (81, 0), (95, 66)])
def test_a_list_is_filled_to_just_over_a_full_page(shell, have, made):
    shell.load("s1_real", {"records": [{"id": "a", "model": "task", "count": have}]} if have else {"none": [{"model": "none", "domain": []}]})
    assert shell.load(SCOPE, {"fill": [{"model": "task", "domain": [], "values": {}, "page": 80, "over": 1}]}) == {"made": made}


def test_a_killed_run_leaves_nothing(shell, odoo_store):
    shell.load(SCOPE, {"records": [{"id": "a", "model": "task"}], "change": [{"model": "ir.config_parameter", "domain": [["key", "=", "limit"]], "values": {"value": "1"}}]})
    shell.stream.close()                                                                                  # what the shell sees when oqa dies
    shell.process.wait(20)
    assert not odoo_store("task") and odoo_store("ir.config_parameter")["5"]["value"] == "17"
    shell.stream = None


def test_the_next_run_cleans_up_after_a_dead_shell(shell, odoo_store):
    shell.load(SCOPE, {"records": [{"id": "a", "model": "task"}], "change": [{"model": "ir.config_parameter", "domain": [["key", "=", "limit"]], "values": {"value": "1"}}]})
    shell.process.kill()
    shell.process.wait(20)
    shell.stream = None
    after = loader.Loader("w")
    assert after.sweep() == {"found": 1, "left": []}
    after.close()
    assert not odoo_store("task") and odoo_store("ir.config_parameter")["5"]["value"] == "17"


def test_data_under_a_screen_the_ai_works_on_stays(shell, odoo_store):
    shell.load(SCOPE, {"records": [{"id": "a", "model": "task"}]})
    shell.close(keep=True)
    after = loader.Loader("w", keep=[SCOPE])
    assert after.sweep() == {"found": 0, "left": []} and after.has(SCOPE)
    after.unload(SCOPE)
    after.close()
    assert not odoo_store("task")


def test_a_record_odoo_does_not_delete_is_named_and_tried_again(shell, odoo_store):
    shell.load(SCOPE, {"records": [{"id": "a", "model": "task", "each": [{"color": "stuck"}, {"color": "red"}]}]})
    assert shell.unload(SCOPE) == ["task 101"]
    assert list(odoo_store("task")) == ["101"] and len(odoo_store("ir.model.data")) == 1


def configure(**changes):
    data = home.read_json(workspace.path("w"))
    home.write_json(workspace.path("w"), {**data, **changes})


def test_reasons_why_there_is_no_shell(odoo_store, monkeypatch):
    shell = home.read_json(workspace.path("w"))["odoo_shell"]
    configure(odoo_shell={**shell, "conf": "broken.conf"})
    with pytest.raises(OqaError, match="database does not exist"):
        loader.Loader("w").open()
    configure(odoo_shell={})
    with pytest.raises(OqaError, match="oqa workspace shell"):
        loader.Loader("w").open()
    configure(odoo_shell=shell, envs={"main": {"url": "https://odoo.example.com", "db": "demo"}})
    with pytest.raises(OqaError, match="only for an Odoo on this computer"):
        loader.Loader("w").open()
    configure(envs={"main": {"url": "http://localhost:8069", "db": "demo"}})
    monkeypatch.setattr(workspace, "database_uuid", lambda *_: "uuid-2")
    with pytest.raises(OqaError, match="another database"):
        loader.Loader("w").open()


def test_the_password_of_the_database_is_not_on_the_command_line(shell):
    assert "secret" not in " ".join(shell.command()) and os.path.isfile(shell.command()[1])
