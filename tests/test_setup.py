import datetime as dt
import json
from zipfile import ZipFile
from xml.etree import ElementTree
from unittest.mock import MagicMock
from pathlib import Path

import pytest

from oqa.ui.data import Data
from oqa.ui.errors import FixtureNeeded, ToolError
from oqa.ui.session import Odoo
from oqa.odoo.rpc import Odoo as Rpc


def test_rpc_writes_are_done_and_noted_with_what_makes_them_risky(tmp_path):
    rpc = MagicMock()
    rpc.call.return_value = 42
    page = MagicMock()
    page.screenshot.return_value = b"evidence"
    o = Odoo(page, rpc, evidence_dir=tmp_path,
             setup_allowed=[["sale.order", "create"], ["sale.order", "action_confirm"]],
             under_test=[["sale.order", "action_cancel"]])
    data = Data(o)

    data.create("sale.order")                                         # outside o.setup(): done, and noted
    with o.setup():
        data.create("res.partner")                                    # not in the approved setup
        data.call("sale.order", "action_cancel", 42)                  # the testcase checks it
        with pytest.raises(ToolError, match="no check"):
            with o.step(1):
                data.create("sale.order")                             # in the middle of a step
        order = data.create("sale.order", key="order", client_order_ref=data.key("ref"))
        data.call("sale.order", "action_confirm", order)
    assert [call.args[1] for call in rpc.call.call_args_list] == ["create", "create", "action_cancel", "create", "create", "action_confirm"]
    kinds = {note for entry in o.log["write_notes"] for note in entry["notes"]}
    assert {"outside_setup", "not_approved", "on_tested_model"} <= kinds


def test_rpc_serializes_dates_in_nested_values_for_setup():
    rpc = Rpc("http://odoo", "test")
    rpc.opener = MagicMock()
    rpc.opener.open.return_value.__enter__.return_value.read.return_value = b'{"result": 42}'
    start = dt.datetime(2026, 5, 8, 9, tzinfo=dt.timezone(dt.timedelta(hours=7)))
    rpc.call("fixture", "create", [{"lines": [(0, 0, {"day": dt.date(2026, 5, 8), "start": start})]}], write=True)

    sent = json.loads(rpc.opener.open.call_args.args[0].data)
    assert sent["params"]["args"][0]["lines"][0][2] == {"day": "2026-05-08", "start": "2026-05-08 02:00:00"}


def test_screen_dates_parse_and_format_in_the_profile_language():
    o = MagicMock()
    o.rpc.user_context = {"lang": "fr_FR"}
    o.rpc.search_read.return_value = [{"date_format": "%d/%m/%Y", "time_format": "%H:%M:%S"}]
    data = Data(o)
    assert data.parse_date("08/05/2026") == dt.date(2026, 5, 8)
    assert data.format_date("2026-05-08") == "08/05/2026"
    o.rpc.search_read.assert_called_once()


def test_parse_date_accepts_dates_already_constructed_by_data_date():
    data = Data(MagicMock())
    day, timestamp = data.date(), data.date(hours=9)
    assert data.parse_date(day) == day
    assert data.parse_date(timestamp) == day
    assert data.parse_date(timestamp, with_time=True) == timestamp


def test_generated_source_fixtures_have_independent_contents(tmp_path):
    data = Data(MagicMock(), work_dir=tmp_path)
    value = "Version A & <approval>"
    first = data.file("fixture.docx", text=value)
    second = data.file("fixture.docx", text="Version B")
    assert first != second
    for path, text in ((first, value), (second, "Version B")):
        with ZipFile(path) as document:
            root = ElementTree.fromstring(document.read("word/document.xml"))
            assert next(node.text for node in root.iter() if node.tag.endswith("}t")) == text
    csv = data.file("fixture.csv", text="Name,Email\nTest,test@example.invalid\n")
    assert csv.read_text(encoding="utf-8").startswith("Name,Email\nTest,")


def test_missing_named_csv_is_generated_from_inline_approved_data(tmp_path):
    data = Data(MagicMock(), case="QA-06", run_id="run-1", work_dir=tmp_path)
    path = data.file("qa06_customers.csv", text="Name,Email\nAda,ada@example.invalid\n")
    assert path.name == "run-1_qa06_customers.csv"
    assert path.read_text(encoding="utf-8-sig") == "Name,Email\nAda,ada@example.invalid\n"


def test_missing_workbook_is_generated_with_explicit_cell_types(tmp_path):
    from openpyxl import load_workbook

    data = Data(MagicMock(), run_id="run-1", work_dir=tmp_path)
    path = data.file("products.xlsx", rows=[["Code", "Price"], ["001", 12.5]])
    book = load_workbook(path, read_only=True)
    try:
        assert list(book.active.values) == [("Code", "Price"), ("001", 12.5)]
    finally:
        book.close()


def test_missing_named_file_without_content_requests_fixture_repair():
    from oqa.ui.errors import FileNeeded

    data = Data(MagicMock(), case="QA-06", work_dir=Path("."))
    with pytest.raises(FileNeeded, match="Generate it from the approved testcase data") as err:
        data.file("qa06_customers.csv")
    assert err.value.diagnosis["file"] == "qa06_customers.csv"


def test_pick_can_return_the_related_record_id_for_setup():
    o = MagicMock()
    o.rpc.search_read.return_value = [{"currency_id": [3, "USD"], "company_ids": [3, 4]}]
    data = Data(o)
    assert data.pick("res.company", field="currency_id") == "USD"
    assert data.pick("res.company", field="currency_id", relation_id=True) == 3
    assert data.pick("res.users", field="company_ids") == [3, 4]


@pytest.mark.parametrize(("approval", "tested", "recovery"), [
    ([], [], "Odoo UI"),
    ([("x.fixture", "create")], [("x.fixture", "*")], "Odoo UI"),
    ([("x.fixture", "create")], [], "data.create"),
])
def test_pick_explains_how_to_recover_a_missing_fixture(tmp_path, approval, tested, recovery):
    rpc = MagicMock()
    rpc.search_read.return_value = []
    o = Odoo(MagicMock(), rpc, evidence_dir=tmp_path, setup_allowed=approval, under_test=tested)
    domain = [("name", "=", "fixture")]
    with pytest.raises(FixtureNeeded) as err:
        Data(o).pick("x.fixture", domain)
    assert err.value.diagnosis["domain"] == domain
    assert recovery in err.value.diagnosis["fixture_recovery"]
    rpc.call.assert_not_called()


def test_missing_source_file_gives_a_recoverable_fixture_hint(tmp_path):
    with pytest.raises(ToolError, match="fixture.docx"):
        Data(MagicMock(), work_dir=tmp_path).file("missing.docx")


def test_click_import_delegates_to_the_list_menu_when_no_top_level_button_exists():
    o = object.__new__(Odoo)
    o.scope = MagicMock()
    o.visible = MagicMock(return_value=[])
    o.diagnose = MagicMock(return_value={})
    o.list = MagicMock()
    o.click(label="Import")
    o.list.open_import.assert_called_once_with()


def test_hidden_button_error_reports_live_condition_and_visible_alternative():
    o = object.__new__(Odoo)
    o.scope = MagicMock()
    o.visible = MagicMock(return_value=[])
    o.diagnose = MagicMock(return_value={"controls": [{"name": "action_create_invoice", "label": "Create Draft Invoice"}]})
    o._form_meta = MagicMock(return_value={"buttons": [{"name": "action_view_invoice", "invisible": "invoice_count == 0"}]})
    o.form = MagicMock()
    o.form.values.return_value = {}
    o.form.record_id.return_value = 42
    o.model = "sale.order"
    o.rpc = MagicMock()
    o.rpc.fields.return_value = {"invoice_count": {"type": "integer"}}
    o.rpc.call.return_value = [{"invoice_count": 0}]
    with pytest.raises(ToolError) as err:
        o.click(name="action_view_invoice")
    assert "invoice_count=0" in str(err.value)
    assert "action_create_invoice 'Create Draft Invoice'" in str(err.value)
    o.rpc.call.assert_called_once_with("sale.order", "read", [[42]], {"fields": ["invoice_count"]})


def test_action_button_xmlid_is_resolved_at_runtime():
    o = object.__new__(Odoo)
    o.scope, o.visible, o.shot, o._click_target, o.settle, o.rpc, o.page = (MagicMock() for _ in range(7))
    button = MagicMock()
    o.rpc.xmlid.return_value = "ir.actions.server", 346
    o.visible.return_value = [button]
    o.click(name="sale.action_invoice")
    o.visible.assert_called_once_with("button[name='346'], [role=tab][name='346']", o.scope.return_value)
    o._click_target.assert_called_once_with(button)


def test_browser_exploration_clicks_only_an_exact_visible_control():
    o = object.__new__(Odoo)
    control = MagicMock()
    control.inner_text.return_value = "Import"
    control.get_attribute.return_value = ""
    o.scope, o.visible, o.shot, o._click_target, o.settle = (MagicMock() for _ in range(5))
    o.visible.return_value = [control]
    o.observe = MagicMock(return_value={"title": "Import"})
    assert o.explore_click("Import") == {"title": "Import"}
    o._click_target.assert_called_once_with(control)
    o.observe.assert_called_once_with()


def test_concurrent_runs_in_the_same_second_generate_different_data_keys(monkeypatch):
    monkeypatch.setattr("oqa.paths.time.strftime", lambda *_: "20261204-000000")
    first = Data(MagicMock(), case="C1")
    second = Data(MagicMock(), case="C1")
    assert first.key("record") != second.key("record")


def test_a_write_on_an_existing_record_is_done_and_noted(tmp_path):
    rpc = MagicMock()
    rpc.call.return_value = [7, 8]
    o = Odoo(MagicMock(), rpc, evidence_dir=tmp_path,
             setup_allowed=[("x", "create"), ("x", "write"), ("y", "write")])
    data = Data(o)
    with o.setup():
        data.create_many("x", 2, lambda i: {"name": data.key(str(i))})
        data.write("x", [7, 9], name="touches an existing record")
        data.write("y", 7, name="touches another model")
        data.write("x", [7, 8], name=data.key("renamed"))
    assert [call.args[1] for call in rpc.call.call_args_list] == ["create", "write", "write", "write"]
    flagged = [(n["model"], n["notes"]) for n in o.log["write_notes"]]
    assert flagged == [("x", ["existing_records"]), ("y", ["existing_records"])]       # [7, 8] were made by this run: no note


def test_saved_ui_fixture_can_be_edited_and_an_existing_record_is_noted(tmp_path):
    page, rpc = MagicMock(), MagicMock()
    o = Odoo(page, rpc, evidence_dir=tmp_path, setup_allowed=[])
    Data(o)
    o.model = "x"
    page.url = "http://odoo/odoo/x/19"
    o.form_fixture()
    assert o.log["write_notes"][-1]["notes"] == ["existing_records"]
    page.url = "http://odoo/odoo/x/new"
    before = o.form_fixture()
    page.url = "http://odoo/odoo/x/20"
    o.remember_saved_fixture(before)
    assert o.form_fixture() == ("x", 20)


def test_generated_children_only_allow_ui_edits_of_new_children_of_an_owned_parent(tmp_path):
    rpc, page = MagicMock(), MagicMock()
    rpc.uid = 6
    rpc.fields.return_value = {
        "child_ids": {"type": "one2many", "relation": "child", "relation_field": "parent_id"},
        "tag_ids": {"type": "many2many", "relation": "child"},
    }
    created_at = "2026-12-04 02:00:00"
    rpc.call.side_effect = [42, [{"id": 42, "create_date": created_at}]]
    rpc.search_read.return_value = [{"id": 71}, {"id": 72}]
    o = Odoo(page, rpc, evidence_dir=tmp_path, setup_allowed=[("parent", "create"), ("child", "write")])
    data = Data(o)
    with pytest.raises(ToolError, match="No setup record"):
        data.generated("parent", "root", "child_ids")
    with o.setup():
        data.create("parent", key="root")
        with pytest.raises(ToolError, match="must be a one2many"):
            data.generated("parent", "root", "tag_ids")
        data.generated("parent", "root", "child_ids")
        data._guard("child", "write", [71])                       # a generated child is not a record this run created over RPC
        assert o.log["write_notes"][-1]["notes"] == ["existing_records"]
    rpc.search_read.assert_called_once_with("child", [
        ("parent_id", "=", 42), ("create_date", ">=", created_at), ("create_uid", "=", 6),
    ], ["id"], limit=0)
    o.model = "child"
    page.url = "http://odoo/odoo/child/71"
    assert o.form_fixture() == ("child", 71)
    page.url = "http://odoo/odoo/child/73"
    o.form_fixture()
    assert o.log["write_notes"][-1]["notes"] == ["existing_records"]


def test_copy_only_registers_the_record_reported_new_by_odoo(tmp_path):
    page, rpc = MagicMock(), MagicMock()
    rpc.uid = 6
    rpc.search_read.side_effect = [[], [], [{"id": 20}]]      # copy lookup, run-owned lookup, copy lookup
    o = Odoo(page, rpc, evidence_dir=tmp_path, setup_allowed=[])
    Data(o)
    o.model = "x"
    page.url = "http://odoo/odoo/x/20"
    when = "2026-12-04 03:04:05"
    o.remember_saved_fixture(("x", 19), copied_since=when)
    o.form_fixture()
    assert o.log["write_notes"][-1]["notes"] == ["existing_records"]
    o.remember_saved_fixture(("x", 19), copied_since=when)
    rpc.search_read.assert_called_with("x", [
        ("id", "=", 20), ("create_uid", "=", 6), ("create_date", ">=", when),
    ], ["id"], limit=1)
    assert o.form_fixture() == ("x", 20)


def test_runner_rpc_uses_the_browser_cookie_store_after_bootstrap():
    rpc = Rpc("http://odoo", "test")
    rpc.opener = MagicMock()
    rpc.browser_request = MagicMock()
    reply = rpc.browser_request.post.return_value
    reply.json.return_value = {"result": 7}

    assert rpc.call("x", "create", [{"name": "fixture"}], write=True) == 7
    assert rpc.browser_request.post.call_args.args == ("http://odoo/web/dataset/call_kw/x/create",)
    reply.dispose.assert_called_once()
    rpc.opener.open.assert_not_called()


def test_generated_docx_uses_the_requested_upload_name_for_each_document(tmp_path):
    data = Data(MagicMock(), run_id="one-run", work_dir=tmp_path)
    first = data.file("ticket-a.docx", text="First & original")
    second = data.file("ticket-b.docx", text="Second <original>")
    assert (first.name, second.name) == ("ticket-a.docx", "ticket-b.docx")
    for path, text in ((first, "First & original"), (second, "Second <original>")):
        with ZipFile(path) as document:
            root = ElementTree.fromstring(document.read("word/document.xml"))
            assert next(node.text for node in root.iter() if node.tag.endswith("}t")) == text
