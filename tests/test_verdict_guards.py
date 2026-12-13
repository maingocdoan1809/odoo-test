"""Session 20261205-075825-bf27 lessons: a group-only column, a check on the record a button moved to, repairs that left data."""
import json
from types import SimpleNamespace

import pytest

from oqa import flow, store
from oqa.odoo import access
from oqa.run import lint, preflight, repair, taxonomy
from oqa.run.commands import record_commands
from oqa.ui import field_reasons, location
from oqa.ui.data import Data
from oqa.ui.errors import ScriptError, SettingMissing
from oqa.ui.fixtures import FixtureCache, stable_labels

SALE_FORM_ARCH = """<form><sheet><field name="order_line"><list editable="bottom">
  <field name="product_id"/><field name="product_uom_qty"/><field name="price_unit"/>
  <field name="discount" string="Disc.%" groups="sale.group_discount_per_so_line" optional="show"/>
</list></field>
<t groups="sale.group_discount_per_so_line"><field name="discount"/></t></sheet></form>"""

FIELDS = {
    "sale.order": {"partner_id": {"type": "many2one", "string": "Customer"},
                   "order_line": {"type": "one2many", "relation": "sale.order.line", "string": "Order Lines"},
                   "state": {"type": "selection", "string": "Status",
                             "selection": [["draft", "Quotation"], ["sent", "Quotation Sent"], ["sale", "Sales Order"], ["cancel", "Cancelled"]]},
                   "invoice_count": {"type": "integer", "string": "Invoice Count"},
                   "invoice_ids": {"type": "many2many", "relation": "account.move", "string": "Invoices"}},
    "sale.order.line": {"product_id": {"type": "many2one", "string": "Product"}, "product_uom_qty": {"type": "float", "string": "Quantity"},
                        "price_unit": {"type": "float", "string": "Unit Price"}, "discount": {"type": "float", "string": "Discount (%)"}},
    "account.move.line": {"quantity": {"type": "float", "string": "Quantity"}, "price_unit": {"type": "float", "string": "Unit Price"}},
    "res.config.settings": {"group_discount_per_so_line": {"type": "boolean", "string": "Discounts"}},
}


class FakeRpc:
    def __init__(self, views=(SALE_FORM_ARCH,)):
        self.views = list(views)
        self.records = {}

    def fields(self, model):
        return FIELDS.get(model, {})

    def search_read(self, model, domain=None, fields=None, limit=80, order=None):
        if model == "ir.ui.view":
            return [{"arch_db": arch} for arch in self.views]
        if model == "ir.model.data":
            return [{"res_id": 7}]
        if model == "ir.model.fields":
            return []
        return self.records.get(model, [])

    def call(self, model, method, args=None, kwargs=None, write=False):
        if model == "res.groups":
            return [{"display_name": "Sales / Discount on lines"}]
        raise AssertionError((model, method))


SCREEN = {"model": "sale.order", "views": {"form": {"fields": [
    {"name": "partner_id"}, {"name": "state"},
    {"name": "order_line", "relation": "sale.order.line",
     "subviews": {"list": {"fields": [{"name": "product_id"}, {"name": "product_uom_qty"}, {"name": "price_unit"}]}}}]}}}


def test_group_only_column_is_an_environment_gap_with_the_setting_name():
    gap = access.field_gap(FakeRpc(), "sale.order.line", "discount", view_models=("sale.order",))
    assert gap["kind"] == "env" and gap["group"] == "sale.group_discount_per_so_line" and gap["setting"] == "Discounts"
    assert "Discounts" in gap["message"]
    assert gap["dependency"]["kind"] == "setting"


def test_missing_notebook_tab_requires_proof_of_a_missing_group(monkeypatch):
    rpc = FakeRpc(views=('<form><notebook><page string="Advanced &amp; More" '
                        'name="advanced" groups="sale.group_discount_per_so_line"/></notebook></form>',))
    monkeypatch.setattr(access, "_group_access", lambda *_: True)
    assert access.page_gap(rpc, "sale.order", label="Advanced & More") is None
    monkeypatch.setattr(access, "_group_access", lambda *_: False)
    gap = access.page_gap(rpc, "sale.order", name="advanced")
    assert gap["dependency"] == {"kind": "setting", "setting": "Discounts",
                                 "group": "sale.group_discount_per_so_line", "page": "advanced"}
    assert access.page_gap(rpc, "sale.order", label="Elsewhere") is None
    rpc.views.append('<form><notebook><page name="advanced"/></notebook></form>')
    assert access.page_gap(rpc, "sale.order", name="advanced") is None


def test_always_hidden_table_uses_known_setting_instead_of_script_error():
    rpc = FakeRpc(views=('<form><page groups="sale.group_discount_per_so_line">'
                        '<field name="order_line"/></page></form>',))
    screen = {"model": "sale.order", "views": {"form": {"fields": [
        {"name": "order_line", "relation": "sale.order.line", "invisible": "1"}]}}}
    source = '''def test(o, data):
    with o.step(1, "Edit lines"):
        o.open("sale.action", record=data.ref("order"))
        o.form.lines.add("order_line", product_id="Test")
'''
    from oqa.ui.intent import Intent
    message, dep, problems = preflight.check(source, lambda _: screen, rpc, intent=Intent({}))
    assert "Discounts" in message and dep["kind"] == "setting" and not problems


class AccountingRpc(FakeRpc):
    uid = 2

    def __init__(self, module_state, effective_groups=()):
        super().__init__(views=['<form><page groups="account.group_account_readonly"><field name="line_ids"/></page></form>'])
        self.records["ir.module.module"] = [{"state": module_state}] if module_state else []
        self.effective_groups = list(effective_groups)

    def fields(self, model):
        if model == "account.move":
            return {"line_ids": {"type": "one2many", "string": "Journal Items"}}
        if model == "res.users":
            return {"all_group_ids": {"type": "many2many"}}
        return super().fields(model)

    def call(self, model, method, args=None, kwargs=None, write=False):
        if model == "res.users":
            return [{"all_group_ids": self.effective_groups}]
        if model == "res.groups":
            return [{"display_name": "Show Accounting Features - Readonly"}]
        return super().call(model, method, args, kwargs, write)


@pytest.mark.parametrize("state", ["uninstallable", "uninstalled", None])
def test_accounting_preflight_reports_missing_addon_for_the_invoicing_only_profile(state):
    script = '''def test(o, data):
    o.open("account.action_move_out_invoice")
    o.new()
    with o.step(1, "Check journal items"):
        o.expect_line("line_ids", row=0, debit=120)
'''
    screen = {"model": "account.move", "views": {"form": {"fields": []}}}
    blocker, dependency, issues = preflight.check(script, lambda _: screen, AccountingRpc(state))
    assert issues == [] and "addon 'accountant' is not installed" in blocker
    assert dependency["kind"] == "module"
    assert dependency["module_state"] == (state or "not_available")

    gap = access.field_gap(AccountingRpc(state), "account.move", "line_ids")
    with pytest.raises(SettingMissing) as error:
        field_reasons.raise_gap(SimpleNamespace(), gap)
    assert error.value.dependency == dependency


def test_accounting_addon_installed_reports_the_missing_group_instead():
    gap = access.field_gap(AccountingRpc("installed"), "account.move", "line_ids")
    assert gap["dependency"]["kind"] == "group"
    assert access.field_gap(AccountingRpc("uninstalled", effective_groups=(7,)), "account.move", "line_ids") is None


def test_unknown_field_is_a_script_gap_with_close_names():
    gap = access.field_gap(FakeRpc(), "account.move.line", "product_uom_qty")
    assert gap["kind"] == "script" and "quantity (Quantity)" in gap["message"]


def test_field_without_group_or_known_reason_stays_unexplained():
    assert access.field_gap(FakeRpc(views=()), "sale.order.line", "discount") is None


DISCOUNT_SCRIPT = '''
def test(o, data):
    o.open("sale.action_quotations_with_onboarding")
    o.new()
    with o.step(1, "Discount"):
        o.form.set(partner_id="x")
        o.form.lines.add("order_line", product_id="p", product_uom_qty=2, price_unit=100, discount=10)
        o.expect_field("state", equals="Quotation")
'''


def test_preflight_blocks_a_group_only_column_before_any_browser_or_data():
    blocker, dependency, problems = preflight.check(DISCOUNT_SCRIPT, lambda xmlid: SCREEN, FakeRpc())
    assert "Discounts" in blocker and dependency["group"] == "sale.group_discount_per_so_line" and problems == []


def test_preflight_ignores_the_mobile_kanban_columns_when_a_list_is_rendered():
    """Odoo 19's sale order line kanban (mobile) shows discount without the group; the desktop list does not."""
    screen = json.loads(json.dumps(SCREEN))
    line = screen["views"]["form"]["fields"][2]
    line["subviews"]["kanban"] = {"fields": [{"name": "product_id"}, {"name": "discount"}]}
    blocker, _, _ = preflight.check(DISCOUNT_SCRIPT, lambda xmlid: screen, FakeRpc())
    assert "Discounts" in blocker
    assert access.rendered_columns({"subviews": {"kanban": {"fields": [{"name": "a"}]}}}) == {"a"}
    assert access.rendered_columns({}) is None


def test_preflight_reports_a_wrong_field_as_a_script_problem():
    script = DISCOUNT_SCRIPT.replace(", discount=10", "").replace('o.expect_field("state"', 'o.expect_field("status"')
    blocker, _, problems = preflight.check(script, lambda xmlid: SCREEN, FakeRpc())
    assert blocker == "" and len(problems) == 1 and "preflight" in problems[0] and "'status'" in problems[0]


def test_preflight_stops_checking_after_the_screen_may_change():
    script = DISCOUNT_SCRIPT.replace("        o.form.lines.add", '        o.click(name="action_confirm")\n        o.form.lines.add')
    assert preflight.check(script, lambda xmlid: SCREEN, FakeRpc()) == ("", None, [])


class Screen:
    def __init__(self, model="sale.order", dialog=None):
        self.model, self.rpc = model, FakeRpc()
        self._dialog = dialog

    def where(self):
        return {"model": self.model, "id": 165, "view": "form", "title": "S00153", **({"dialog": self._dialog} if self._dialog else {})}

    def diagnose(self):
        return {}


def test_a_value_no_record_of_the_model_can_have_is_a_script_error_not_a_fail():
    with pytest.raises(ScriptError, match="sale.order.state cannot be 'Draft'.*Sales Order.*sale.order #165"):
        field_reasons.impossible_value(Screen(), "state", "Draft")
    field_reasons.impossible_value(Screen(), "state", "Quotation")          # a real choice stays a product check
    field_reasons.impossible_value(Screen(dialog="Create invoice(s)"), "state", "Draft")   # dialogs have their own model


def test_missing_line_column_reason_raises_the_setting_gap():
    with pytest.raises(SettingMissing) as error:
        field_reasons.missing_column(Screen(), "order_line", "discount")
    assert error.value.dependency["setting"] == "Discounts"


def test_location_text_names_model_record_view_and_dialog():
    assert location.describe({"model": "account.move", "id": 57, "view": "form", "title": "Draft Invoice (S00153)"}) == \
        "account.move #57 form 'Draft Invoice (S00153)'"
    assert location.describe({}) == ""
    assert "dialog 'Create invoice(s)' open" in location.describe({"model": "sale.order", "dialog": "Create invoice(s)"})


def test_commands_record_where_each_screen_change_left_the_browser():
    places = iter([{"model": "sale.order", "id": 1}, {"model": "account.move", "id": 9}, {"model": "account.move", "id": 9}])
    session = SimpleNamespace(current={"n": 3}, where=lambda: next(places))
    commands = []
    call = record_commands(commands, session)
    call("o.click", lambda: None)
    call("o.dialog.click", lambda: None)
    call("o.form.save", lambda: None)
    call("o.expect_field", lambda: None)
    assert [c.get("at") for c in commands] == ["sale.order #1", "account.move #9", None, None]


@pytest.mark.parametrize(("result", "kind"), [
    ({"verdict": "FAIL"}, "PRODUCT"),
    ({"verdict": "BLOCKED", "dependency": {"kind": "setting"}}, "ENV"),
    ({"verdict": "ERROR", "error": "ScriptError: sale.order.state cannot be 'Draft'"}, "SCRIPT"),
    ({"verdict": "ERROR", "error": "preflight: the form has no field"}, "SCRIPT"),
    ({"verdict": "ERROR", "error": "ToolError: Found 0 enabled button controls"}, "UI"),
    ({"verdict": "NEEDS_SETUP"}, "SETUP"),
    ({"verdict": "PASS"}, ""),
])
def test_error_classes(result, kind):
    assert taxonomy.classify(result) == kind


def test_a_verified_check_can_supply_the_verdict_reason_without_another_reply():
    result = {"verdict": "PASS", "steps": [{"n": 1, "status": "PASS",
                                              "checks": [{"detail": "The visible form is Draft."}]}]}
    calls = []

    def ask(role, prompt, **kwargs):
        calls.append(role)
        return "VERDICT PASS [RUN]:\nCHECK 1 [S1.C1]: The visible form is Draft."

    assert repair.review(result, "", 1, "", ask, lambda *_: None, can_repair=True,
                         expectations={1: "The form is Draft."}) == (None, "")
    assert calls == ["verify"]
    assert result["agent_judgement"] == "VERDICT PASS: The visible form is Draft."


def test_a_failed_check_citation_disambiguates_the_generic_run_marker():
    result = {"verdict": "FAIL", "steps": [{"n": 1, "status": "FAIL", "error": "Amount was 900."}]}
    answer = "VERDICT FAIL [RUN]: The amount changed to 900.\nCHECK 1 [S1.FAIL]: Amount was 900."
    assert repair.review(result, "", 1, "", lambda *_: answer, lambda *_: None, can_repair=True,
                         expectations={1: "Amount is 450."}) == (None, "")
    assert result["verified_evidence"] == "FAILED_STEP"


def test_fail_header_without_colon_still_requires_audit_and_check_evidence():
    result = {"verdict": "FAIL", "steps": [{"n": 1, "status": "FAIL", "error": "Amount was 900."}]}
    reply = "VERDICT FAIL [FAILED_STEP]\nCHECK 1 [S1.FAIL]: Amount was 900."
    audit = "\nAUDIT SETUP: Used the approved record.\nAUDIT ACTION: Changed quantity.\nAUDIT CHECK: Amount was 900."
    answers = iter([reply, reply + audit])
    assert repair.review(result, "", 1, "", lambda *_: next(answers), lambda *_: None, can_repair=True,
                         expectations={1: "Amount is 450."}, audit_context="Approved quantity change.") == (None, "")
    assert result["agent_judgement"] == "VERDICT FAIL: Amount was 900."
    assert len(result["fail_audit"]) == 3


def test_complete_fail_audit_can_arrive_with_the_verdict():
    result = {"verdict": "FAIL", "steps": [{"n": 1, "status": "FAIL", "error": "Amount was 900."}]}
    reply = ("VERDICT FAIL [FAILED_STEP]: Amount was 900.\nCHECK 1 [S1.FAIL]: Amount was 900.\n"
             "AUDIT SETUP: Used approved record.\nAUDIT ACTION: Changed quantity.\nAUDIT CHECK: Amount was 900.")
    calls = []

    def ask(role, prompt):
        calls.append(prompt)
        return reply

    assert repair.review(result, "", 1, "", ask, lambda *_: None, can_repair=True,
                         expectations={1: "Amount is 450."}, audit_context="Approved quantity change.") == (None, "")
    assert len(calls) == 1 and "CHECK 1 [S1.FAIL]" in calls[0]
    assert len(result["fail_audit"]) == 3


@pytest.mark.parametrize("header", ["VERDICT PASS [RUN]:", "VERDICT: PASS —"])
def test_verdict_accepts_check_markers_on_the_same_line(header):
    result = {"verdict": "PASS", "steps": [
        {"n": 1, "status": "PASS", "checks": [{"detail": "field name shows First"}]},
        {"n": 2, "status": "PASS", "checks": [{"detail": "field name shows Second"}]},
    ]}
    reply = f"{header} Updated name. CHECK 1 [S1.C1]: First. CHECK 2 [S2.C1]: Second."
    assert repair.review(result, "", 2, "", lambda *_: reply, lambda *_: None, can_repair=True,
                         expectations={1: "Name is First", 2: "Name is Second"}) == (None, "")
    assert result["agent_judgement"] == "VERDICT PASS: Updated name."
    assert set(result["verified_expectations"]) == {1, 2}


def test_failed_step_evidence_names_the_record_the_check_ran_on():
    evidence, detail = repair._evidence({"verdict": "FAIL", "steps": [
        {"n": 3, "status": "FAIL", "error": "Field state: expected = 'Draft'", "at": "sale.order #165 form 'S00153'"}]}, [3])
    assert evidence == "FAILED_STEP" and "sale.order #165" in detail


def test_setup_labels_are_found_through_variables_and_direct_calls():
    source = '''
def test(o, data):
    customer = data.key("customer")
    subject = data.key("subject")
    with o.setup():
        data.create("res.partner", name=customer)
        data.create("product.template", name=data.key("service"))
    with o.step(1):
        o.form.set(name=subject)
'''
    assert stable_labels(source) == {"customer", "service"}


def test_setup_keys_stay_for_the_case_run_and_step_keys_change_per_attempt():
    o = SimpleNamespace(rpc=None, log={"rpc_writes": []})
    first = Data(o, case="C1", run_id="attempt1", fixture_run="caserun")
    first.stable = {"customer"}
    second = Data(o, case="C1", run_id="attempt2", fixture_run="caserun")
    second.stable = {"customer"}
    assert first.key("customer") == second.key("customer") and first.key("customer").endswith("_caserun")
    assert first.key("ticket") != second.key("ticket")


def test_setup_records_are_reused_only_while_untouched(tmp_path):
    rpc = FakeRpc()
    cache = FixtureCache(tmp_path / "fixtures.json", rpc)
    cache.remember("res.partner", {"name": "A"}, 11)
    rpc.records["res.partner"] = [{"id": 11, "create_date": "2026-12-05 08:00:00", "write_date": "2026-12-05 08:00:00"}]
    assert FixtureCache(tmp_path / "fixtures.json", rpc).find("res.partner", {"name": "A"}) == 11
    rpc.records["res.partner"] = [{"id": 11, "create_date": "2026-12-05 08:00:00", "write_date": "2026-12-05 08:03:00"}]
    assert cache.find("res.partner", {"name": "A"}) is None
    assert cache.find("res.partner", {"name": "B"}) is None


def test_data_create_reuses_a_cached_setup_record(tmp_path):
    rpc = FakeRpc()
    created = []
    rpc.call = lambda model, method, args=None, kwargs=None, write=False: created.append(args) or 21
    o = SimpleNamespace(rpc=rpc, log={"rpc_writes": []}, in_setup=True, current=None, under_test=set(), setup_allowed=None)
    cache = FixtureCache(tmp_path / "fixtures.json", rpc)
    Data(o, case="C1", fixtures=cache).create("res.partner", key="customer", name="A")
    rpc.records["res.partner"] = [{"id": 21, "create_date": "t", "write_date": "t"}]
    data = Data(o, case="C1", fixtures=cache)
    assert data.create("res.partner", key="customer", name="A") == 21 and len(created) == 1
    assert data.refs["customer"] == 21 and o.log["rpc_writes"][-1]["op"] == "reuse"


def test_bare_numbers_in_expect_text_are_refused():
    script = 'def test(o, data):\n    with o.step(1, "Totals"):\n        o.expect_text("18")\n        o.expect_text("Draft")\n'
    problems = lint.check(script)
    assert len([p for p in problems if "expect_text('18')" in p]) == 1 and not any("Draft" in p for p in problems)


def _case(tmp_path):
    import openpyxl
    from oqa import workspace
    wb = openpyxl.Workbook()
    wb.active.append(["ID", "Title"])
    wb.save(tmp_path / "w.xlsx")
    workspace.save("w", {"envs": {"main": {"url": "http://x", "db": "d"}}})
    sid = store.new_session("w", str(tmp_path / "w.xlsx"), {"profile": "admin"})
    store.add_cases(sid, [{"id": "C1", "sheet": "Sheet", "row": 2, "rows": [2], "title": "Discount", "steps": "", "expected": ""}])
    store.update_case(sid, "C1", analysis={"steps": [{"n": 1}], "under_test": [], "setup": []}, status="QUEUED")
    return sid


def test_a_group_only_field_blocks_the_case_before_any_run(tmp_path, monkeypatch):
    sid = _case(tmp_path)
    monkeypatch.setattr(flow.sitemap, "screen", lambda rpc, ws, profile, xmlid: SCREEN)
    asked = []

    def ask(role, prompt, **kw):
        asked.append(role)
        return DISCOUNT_SCRIPT

    result = flow.run_case(sid, "C1", ask=ask, runner=lambda *a, **kw: pytest.fail("ran a blocked case"), rpc=FakeRpc())
    assert result["verdict"] == "BLOCKED" and result["error_class"] == "ENV" and "Discounts" in result["error"]
    # The agent is asked once whether the testcase needs the field; keeping it blocks the case for the user.
    assert result["dependency"]["group"] == "sale.group_discount_per_so_line" and asked == ["write", "fix", "fix"]


def test_the_agent_can_drop_a_field_the_testcase_does_not_need(tmp_path, monkeypatch):
    sid = _case(tmp_path)
    monkeypatch.setattr(flow.sitemap, "screen", lambda rpc, ws, profile, xmlid: SCREEN)
    answers = iter([DISCOUNT_SCRIPT, "VERDICT BLOCKED [BLOCKER]: step 1 enters a 10% line discount, which needs Discounts"])
    result = flow.run_case(sid, "C1", ask=lambda role, prompt, **kw: next(answers),
                           runner=lambda *a, **kw: pytest.fail("ran a blocked case"), rpc=FakeRpc())
    assert result["verdict"] == "BLOCKED" and "Discounts" in result["agent_judgement"]
    runs = []
    answers = iter([DISCOUNT_SCRIPT, DISCOUNT_SCRIPT.replace(", discount=10", "")])
    store.update_case(sid, "C1", status="QUEUED", result=None)
    flow.run_case(sid, "C1", ask=lambda role, prompt, **kw: next(answers),
                  runner=lambda *a, **kw: runs.append(1) or {"verdict": "PASS", "steps": []}, rpc=FakeRpc())
    assert runs == [1]


def test_fresh_runs_are_capped_per_case(tmp_path):
    sid = _case(tmp_path)
    from oqa import workspace
    workspace.save("w", {"envs": {"main": {"url": "http://x", "db": "d"}}, "max_live_runs": 3})
    script = 'def test(o, data):\n    with o.step(1, "Open"):\n        o.expect_visible(view="form")\n'
    runs = []

    def run(*args, **kwargs):
        runs.append(1)
        return {"verdict": "ERROR", "error": f"ToolError: failure {len(runs)}", "steps": [{"n": 1, "status": "ERROR"}]}

    result = flow.run_case(sid, "C1", ask=lambda role, prompt, **kw: script + f'        o.expect_text("x{len(runs)}")\n', runner=run)
    assert result["verdict"] == "BLOCKED" and "Run budget used: 3" in result["error"] and len(runs) == 3


def test_runs_only_new_repairs_that_change_the_failing_operation(tmp_path):
    sid = _case(tmp_path)
    template = ('def test(o, data):\n    with o.step(1, "Open"):\n        o.click(label="{label}")\n'
                '        o.expect_visible(view="form")\n')
    scripts = [template.format(label=label) for label in ("First", "Second", "Third", "Fourth")]

    def repair(source):
        return "REPAIR: The active toolbar shows a different control. Click that control.\n```python\n" + source + "```"

    replies = iter([
        scripts[0],
        repair(scripts[0].replace('view="form"', 'view="list"')),
        repair(scripts[1]),
        repair(scripts[0].replace('"Open"', '"Open again"')),
        repair(scripts[2]),
        repair(scripts[3]),
    ])
    runs = []

    def run(_session, _case, source, *_):
        runs.append(source.read_text(encoding="utf-8"))
        if len(runs) == len(scripts):
            return {"verdict": "PASS", "steps": []}
        return {"verdict": "ERROR", "error": "The control could not be used", "steps": [{"n": 1, "status": "ERROR"}],
                "commands": [{"name": "o.click", "status": "error", "step": 1, "line": 3}]}

    result = flow.run_case(sid, "C1", ask=lambda *_a, **_kw: next(replies), runner=run)

    assert result["verdict"] == "PASS"
    assert runs == scripts
    events = store.events(sid)
    assert sum(event["kind"] == "repair_rejected" for event in events) == 2
    assert sum(event["kind"] == "repair_ready" for event in events) == 3


def test_agent_calls_are_capped_per_case(tmp_path):
    sid = _case(tmp_path)
    workspace_data = json.loads(json.dumps({"envs": {"main": {"url": "http://x", "db": "d"}}, "max_agent_calls": 2,
                                            "max_live_runs": 9}))
    from oqa import workspace
    workspace.save("w", workspace_data)
    script = 'def test(o, data):\n    with o.step(1, "Open"):\n        o.expect_visible(view="form")\n'
    runs = []

    def run(*args, **kwargs):
        runs.append(1)
        return {"verdict": "ERROR", "error": f"ToolError: failure {len(runs)}", "steps": [{"n": 1, "status": "ERROR"}]}

    result = flow.run_case(sid, "C1", ask=lambda role, prompt, **kw: script + f'        o.expect_text("x{len(runs)}")\n', runner=run)
    assert result["verdict"] == "BLOCKED" and "Budget reached" in result["error"] and len(runs) == 2
