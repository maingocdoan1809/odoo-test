"""FormSim replays Odoo's Form over RPC: onchange under control, findings instead of exceptions (odoo/formsim.py, ui/shadow.py)."""
from types import SimpleNamespace

import pytest

from oqa.odoo import formsim
from oqa.odoo.formlines import LineSet
from oqa.odoo.formplan import plan
from oqa.odoo.formsim import FormSim
from oqa.ui.shadow import Shadow

KIND = [["goods", "Goods"], ["service", "Service"]]
STATE = [["draft", "Draft"], ["sale", "Sales Order"]]
VIEW = {"fields": [
    {"name": "state", "type": "selection", "selection": STATE, "invisible": False, "readonly": True, "required": False},
    {"name": "kind", "type": "selection", "selection": KIND, "invisible": False, "readonly": False, "required": True},
    {"name": "discount", "type": "float", "invisible": "kind != 'service'", "readonly": "state == 'sale'", "required": False},
    {"name": "partner_id", "type": "many2one", "relation": "res.partner", "domain": "[('tag', '=', kind)]",
     "invisible": False, "readonly": False, "required": "kind == 'service'"},
    {"name": "note", "type": "char", "invisible": "kind == 'goods'", "readonly": False, "required": "kind == 'service'"},
    {"name": "urgent", "type": "boolean", "invisible": False, "readonly": False, "required": True},
    {"name": "line_ids", "type": "one2many", "relation": "x.line", "invisible": False, "readonly": False, "required": True},
]}


class Rpc:
    """Odoo's answers for one model: kind=service moves discount and partner, and warns once."""
    user_context = {"lang": "en_US"}

    def __init__(self, *, count=1, partners=((7, "Azure"),), reject_args=False):
        self.calls, self.count, self.partners, self.reject_args = [], count, partners, reject_args

    def call(self, model, method, args=None, kwargs=None, write=False):
        self.calls.append((model, method, args, kwargs))
        if method == "onchange":
            payload, names = args[1], args[2]
            if names == ["kind"] and payload.get("kind") == "service":
                return {"value": {"discount": 5.0, "partner_id": {"id": 7, "display_name": "Azure"}, "line_ids": [[0, 0, {}], [4, 9]]},
                        "warning": {"title": "Heads up", "message": "services need a partner"}}
            return {"value": {"state": "draft", "kind": "goods"} if not names else {}}
        if method == "name_search":
            if self.reject_args and "args" in kwargs:
                raise TypeError("unexpected keyword 'args'")
            return [[i, n] for i, n in self.partners if kwargs["name"].casefold() in n.casefold()]
        if method == "search_count":
            return self.count
        if method == "read":
            return [{"state": "sale", "kind": "service", "discount": 3.0, "partner_id": [7, "Azure"]}]
        raise AssertionError(method)


def sim(rpc=None, **kw):
    return FormSim(rpc or Rpc(), "x.order", VIEW, **kw).open()


def codes(found):
    return [f["code"] for f in found]


def test_open_is_one_onchange_without_a_field_and_blank_for_the_rest():
    s = sim()
    assert s.values["kind"] == "goods" and s.values["discount"] == 0 and s.values["note"] is False and len(s.values["line_ids"]) == 0
    assert [c[1] for c in s.rpc.calls] == ["onchange"]                        # the server adds the defaults itself
    assert s.rpc.calls[0][2][0] == [] and s.rpc.calls[0][2][1] == {} and s.rpc.calls[0][2][2] == []


def test_a_saved_record_sends_only_its_edits_and_a_new_one_sends_every_field():
    saved = FormSim(Rpc(), "x.order", VIEW, record_id=4).open()
    saved.set("kind", "Service")
    call = [c for c in saved.rpc.calls if c[1] == "onchange"][-1]
    assert call[2][0] == [4] and call[2][1] == {"kind": "service"} and call[2][2] == ["kind"]
    new = sim()
    new.set("kind", "Service")
    sent = [c for c in new.rpc.calls if c[1] == "onchange"][-1][2][1]
    assert sent["kind"] == "service" and set(sent) == {"state", "kind", "discount", "partner_id", "note", "urgent", "line_ids"}
    assert sent["line_ids"] == []                                          # a list travels as commands


def test_set_merges_what_onchange_moved():
    s = sim()
    out = s.set("kind", "Service")                                  # the label resolves to the key
    call = [c for c in s.rpc.calls if c[1] == "onchange"][-1]
    assert call[2][2] == ["kind"]
    assert call[2][3]["partner_id"] == {"fields": {"display_name": {}}}
    assert s.values["discount"] == 5.0 and s.values["partner_id"] == 7 and s.names["res.partner", 7] == "Azure"
    assert s.values["line_ids"].ids()[1] == 9 and len(s.values["line_ids"]) == 2 and s.moved == {"discount", "partner_id", "line_ids"}
    assert codes(out) == ["onchange_warning"] and "services need a partner" in out[0]["message"]
    assert s.state("discount", "invisible") is False


def test_what_form_refuses_becomes_a_finding():
    s = sim()
    out = s.set("discount", 3)                                      # hidden while kind is goods
    assert codes(out) == ["set_hidden"] and out[0]["expression"] == "kind != 'service'"
    assert codes(s.set("state", "Sales Order")) == ["set_readonly"]
    assert codes(s.set("nope", 1)) == ["not_in_view"]
    s.set("kind", "service")
    s.values["state"] = "sale"
    assert codes(s.set("discount", 2)) == ["set_readonly"]          # `state == 'sale'` now holds


def test_a_value_that_is_not_a_choice_is_reported_and_not_followed():
    s = sim()
    out = s.set("kind", "Gadget")
    assert codes(out) == ["bad_selection"] and "goods=Goods" in out[0]["message"] and "kind" in s.unresolved
    assert s.values["kind"] == "goods"


def test_many2one_is_resolved_by_name_inside_its_evaluated_domain_and_checked_against_it():
    rpc = Rpc(count=0)
    s = sim(rpc)
    s.values["kind"] = "service"
    out = s.set("partner_id", "azure")
    search = [c for c in rpc.calls if c[1] == "name_search"][0]
    assert search[0] == "res.partner" and search[3]["args"] == [["tag", "=", "service"]] and search[3]["name"] == "azure"
    assert s.values["partner_id"] == 7 and codes(out) == ["not_selectable"]
    assert [c for c in rpc.calls if c[1] == "search_count"][0][2] == [[["tag", "=", "service"], ["id", "=", 7]]]
    assert not [f for f in sim(Rpc(count=1)).set("partner_id", 7) if f["code"] == "not_selectable"]


def test_many2one_display_names_are_scoped_to_the_related_model():
    class OrderRpc(Rpc):
        def call(self, model, method, args=None, kwargs=None, write=False):
            if method == "onchange" and args[2] == ["partner_id"]:
                return {"value": {"currency_id": {"id": 1, "display_name": "USD"},
                                  "pricelist_id": [1, "Lab USD Standard"]}}
            return super().call(model, method, args, kwargs, write)

    view = {"fields": [*VIEW["fields"],
                       {"name": "currency_id", "type": "many2one", "relation": "res.currency"},
                       {"name": "pricelist_id", "type": "many2one", "relation": "product.pricelist"}]}
    s = FormSim(OrderRpc(), "x.order", view).open()
    s.set("partner_id", "Azure")

    assert s.drift({"currency_id": "USD", "pricelist_id": "Lab USD Standard"}) == []
    [warning] = s.drift({"currency_id": "EUR", "pricelist_id": "Lab USD Standard"})
    assert (warning["code"], warning["field"], warning["expected"]) == ("onchange_drift", "currency_id", "USD")


def test_a_domain_the_tool_cannot_evaluate_is_not_judged():
    view = {"fields": [{**VIEW["fields"][3], "domain": "[('company_id', 'in', allowed_company_ids)]"}]}
    s = FormSim(Rpc(), "x.order", view).open()
    assert s.domain_of("partner_id") is None and codes(s.set("partner_id", 7)) == []


def test_name_search_falls_back_to_the_domain_keyword_of_newer_odoo():
    s = sim(Rpc(reject_args=True))
    s.set("partner_id", "Azure")
    assert s.values["partner_id"] == 7


def test_save_refuses_what_forms_save_refuses():
    s = sim()
    assert [f["field"] for f in s.missing_required()] == []        # kind=goods: only `urgent` (boolean) and the list are exempt
    s.values["kind"] = "service"
    assert [f["field"] for f in s.missing_required()] == ["partner_id", "note"]
    s.values["note"] = "x"
    s.fields["note"] = {**s.fields["note"], "invisible": "kind == 'service'"}
    assert [f["field"] for f in s.missing_required()] == ["partner_id"]


def test_save_validates_the_field_even_when_its_page_is_hidden():
    arch = """<form><notebook><page invisible="hide_page">
        <field name="ref" required="first" invisible="hide_first"/>
        <field name="ref" required="second" invisible="hide_second"/>
    </page></notebook></form>"""
    sim = FormSim(Rpc(), "x.order", formsim.meta.parse_arch(arch))
    sim.values.update(hide_page=True, first=False, second=True, hide_first=True, hide_second=False)
    assert sim.state("ref", "invisible") is True
    assert [(f["code"], f["field"]) for f in sim.missing_required()] == [("required_missing", "ref")]
    sim.values["hide_second"] = True
    assert sim.missing_required() == []


def test_drift_compares_what_onchange_computed_with_what_the_screen_shows():
    s = sim()
    s.set("kind", "service")
    assert s.drift({"kind": "Service", "discount": "5.00", "partner_id": "Azure"}) == []
    drift = s.drift({"kind": "Service", "discount": "7.00", "partner_id": "Contoso"})
    assert [(f["field"], f["expected"], f["actual"]) for f in drift] == [("discount", 5.0, "7.00"), ("partner_id", "Azure", "Contoso")]
    assert all(f["code"] == "onchange_drift" for f in drift)
    assert s.drift({"discount": "5,00 €", "line_ids": "x", "note": None}) == []     # a format it cannot parse, a list: no opinion


def test_plan_is_a_dry_run_in_order():
    out = plan(Rpc(), "x.order", VIEW, [("kind", "service"), ("note", "ok")])
    assert [s["set"] for s in out["steps"]] == ["kind", "note"] and out["steps"][0]["moved"] == ["discount", "line_ids", "partner_id"]
    assert out["fields"]["discount"]["invisible"] is False and out["required_missing"] == []     # the onchange filled the partner
    assert out["warnings"][0]["title"] == "Heads up"
    assert [f["field"] for f in plan(Rpc(), "x.order", VIEW, [("kind", "service")])["required_missing"]] == ["note"]


def test_saved_record_is_read_not_defaulted():
    s = FormSim(Rpc(), "x.order", VIEW, record_id=4).open()
    assert s.values["state"] == "sale" and s.values["partner_id"] == 7 and s.state("discount", "readonly") is True


def test_x2many_commands():
    lines = LineSet([1, 2])
    lines.apply([[2, 1, False], [4, 3], [0, 0, {}]])
    assert lines.ids()[:2] == [2, 3] and len(lines) == 3
    lines.apply([[5], [6, 0, [8, 9]]])
    assert lines.ids() == [8, 9]


# ---- the shadow beside the run ------------------------------------------------------------------------------------

def make_o(rpc=None, shown=None):
    o = SimpleNamespace(
        model="x.order", rpc=rpc or Rpc(), current={"n": 2}, log={"steps": []}, page=SimpleNamespace(url="http://odoo/new"),
        _form_meta=lambda: VIEW, form=SimpleNamespace(row=None, record_id=lambda: None, values=lambda: dict(shown or {})))
    o.shadow = Shadow(o)
    return o


def test_shadow_records_findings_on_the_step_and_the_run_once_and_never_raises():
    shown = {"kind": "Service", "discount": "5.00", "partner_id": "Azure"}
    o = make_o(shown=shown)
    o.shadow.after_set("kind", "service")                              # the screen agrees with onchange: only its warning
    shown["discount"] = "9.00"                                         # the client now shows something else
    o.shadow.after_set("discount", 5)
    found = o.log["findings"]
    assert [f["code"] for f in found] == ["onchange_warning", "onchange_drift"] and all(f["step"] == 2 for f in found)
    assert o.current["findings"] == found
    o.shadow.after_set("discount", 5)                                  # same message again: not repeated
    assert len(o.log["findings"]) == 2


def test_shadow_stops_after_an_error_and_says_so_once():
    class Broken(Rpc):
        def call(self, model, method, args=None, kwargs=None, write=False):
            raise RuntimeError("no onchange here")

    o = make_o(Broken())
    o.shadow.after_set("kind", "service")
    o.shadow.after_set("kind", "goods")
    assert [f["code"] for f in o.log["findings"]] == ["shadow_stopped"] and "no onchange here" in o.log["findings"][0]["message"]


def test_required_check_at_save_needs_the_screen_to_agree_and_skips_an_expected_refusal():
    o = make_o(shown={"kind": "Service", "partner_id": "", "note": "typed"})
    o.shadow.after_set("kind", "service")
    o.log["findings"].clear()
    o.shadow.sim.values["partner_id"] = False
    o.shadow.before_save(expect_error=True)
    assert not o.log["findings"]
    o.shadow.before_save()
    assert [f["field"] for f in o.log["findings"]] == ["partner_id"]          # note is filled on screen: not reported


def test_shadow_can_be_turned_off_and_reset_starts_from_defaults(monkeypatch):
    monkeypatch.setenv("OQA_SHADOW", "0")
    o = make_o()
    o.shadow.after_set("kind", "service")
    assert not o.log.get("findings") and o.shadow.sim is None
    monkeypatch.delenv("OQA_SHADOW")
    o = make_o()
    o.shadow.after_set("kind", "service")
    first = o.shadow.sim
    o.shadow.reset()
    o.shadow.after_set("kind", "service")
    assert o.shadow.sim is not first


def test_form_set_feeds_the_shadow_after_the_screen_settled(monkeypatch):
    from oqa.ui.widgets import Form
    events = []
    o = SimpleNamespace(visible=lambda *a, **k: [], scope=lambda: None, settle=lambda: events.append("settle"), shadow=SimpleNamespace(after_set=lambda n, v: events.append((n, v))))
    form = Form(o)
    monkeypatch.setattr(form, "_set_one", lambda name, value, **kw: events.append(("typed", name)))
    form.set(kind="service")
    assert events == [("typed", "kind"), "settle", ("kind", "service")]
    form.row = object()                                                  # a table row: not followed
    form.set(qty=1)
    assert events[-2:] == [("typed", "qty"), "settle"]


def test_plan_says_which_records_a_many2one_offers_after_the_value_that_drives_it():
    out = plan(Rpc(), "x.order", VIEW, [("kind", "service")])
    assert out["fields"]["partner_id"]["domain"] == [["tag", "=", "service"]]
    assert plan(Rpc(), "x.order", VIEW, [])["fields"]["partner_id"]["domain"] == [["tag", "=", "goods"]]


def test_form_plan_command_prints_the_dry_run(monkeypatch, capsys):
    import json
    from oqa import cli
    from oqa import workspace
    monkeypatch.setattr(workspace, "rpc", lambda ws, env="main", profile="admin": Rpc())
    monkeypatch.setattr("oqa.odoo.sitemap.screen", lambda rpc, ws, profile, xmlid, **kw: {"model": "x.order", "views": {"form": VIEW}})
    assert cli.main(["form", "plan", "x.action", "--ws", "w", "--set", "kind=service", "--set", "note=ok"]) == 0
    out = json.loads(capsys.readouterr().out)
    assert [s["set"] for s in out["steps"]] == ["kind", "note"] and out["fields"]["discount"]["invisible"] is False
    assert cli.main(["form", "plan", "x.action", "--ws", "w", "--set", "kind"]) == 2


def test_a_field_the_script_did_not_set_through_the_simulation_is_never_compared():
    s = sim()                                         # a new record: every field counts as changed, none as touched
    assert s.drift({"kind": "Service", "state": "Sales Order", "partner_id": "Nobody"}) == []
    s.set("kind", "service")
    assert {f["field"] for f in s.drift({"kind": "Goods", "state": "Sales Order"})} == {"kind"}


def test_form_plan_command_runs_row_steps_in_the_order_typed(monkeypatch, capsys):
    import json
    from oqa import cli
    from oqa import workspace
    from tests.ui.forms.test_form_lines import VIEW as ORDER_VIEW, OrderRpc
    monkeypatch.setattr("oqa.workspace.rpc", lambda ws, env="main", profile="admin": OrderRpc())
    monkeypatch.setattr("oqa.odoo.sitemap.screen", lambda rpc, ws, profile, xmlid, **kw: {"model": "sale.order", "views": {"form": ORDER_VIEW}})
    assert cli.main(["form", "plan", "x.action", "--ws", "w", "--add-line", "order_line:product_id=Desk,product_uom_qty=2",
                     "--set", "partner_id=Azure", "--edit-line", "order_line:0:product_uom_qty=3"]) == 0
    out = json.loads(capsys.readouterr().out)
    assert [s["set"] for s in out["steps"]] == ["+order_line", "partner_id", "~order_line:0"] and out["fields"]["amount_total"]["value"] == 300.0
    assert cli.main(["form", "plan", "x.action", "--ws", "w", "--edit-line", "order_line:x:a=1"]) == 2
    assert cli.main(["form", "plan", "x.action", "--ws", "w", "--add-line", "order_line:oops"]) == 2


@pytest.mark.parametrize(("major", "first", "second"), [(17, "args", "domain"), (18, "args", "domain"), (19, "domain", "args"), (None, "args", "domain")])
def test_name_search_takes_the_domain_the_way_the_servers_version_spells_it(major, first, second):
    class Strict(Rpc):
        """Odoo 19's name_search has `domain`, Odoo 17 and 18 have `args`: the other spelling is a TypeError."""
        def call(self, model, method, args=None, kwargs=None, write=False):
            if method == "name_search":
                self.calls.append((model, method, args, kwargs))
                if (major or 0) >= 19 and "args" in kwargs or (major or 0) < 19 and "domain" in kwargs:
                    raise TypeError("unexpected keyword")
                return [[7, "Azure"]]
            return super().call(model, method, args, kwargs, write)

    rpc = Strict()
    rpc.major = major
    s = sim(rpc)
    s.set("partner_id", "Azure")
    searches = [c[3] for c in rpc.calls if c[1] == "name_search"]
    assert len(searches) == 1 and first in searches[0] and second not in searches[0] and s.values["partner_id"] == 7


def test_the_shadow_opens_a_new_form_with_the_defaults_of_the_action_context():
    """Seen on oqa_logic_lab: "Service Orders" (context {'default_kind': 'service'}) opened a form of kind goods in the
    simulation, so every field shown for services was reported as hidden when the script set it."""
    class ActionRpc(Rpc):
        def action(self, xmlid):
            return {"context": "{'default_kind': 'service', 'search_default_open': 1, 'uid': uid}"}

    o = make_o(ActionRpc())
    o.action_xmlid = "x.service_orders"
    o.shadow.after_set("note", "ok")
    first = [c for c in o.rpc.calls if c[1] == "onchange"][0]
    assert first[3]["context"]["default_kind"] == "service" and "search_default_open" not in first[3]["context"]
    o.shadow.reset()
    o.action_xmlid = None                                              # no action known (opened by menu): no context, no error
    o.shadow.after_set("note", "ok")
    assert "default_kind" not in [c for c in o.rpc.calls if c[1] == "onchange"][-1][3]["context"]


def test_a_name_the_domain_does_not_offer_is_reported_not_dropped_in_silence():
    """Seen on oqa_logic_lab: choosing a partner that is not a customer (domain on the field) or a product that is not for sale
    left the field unresolved with no finding, while the screen could never offer that record either."""
    class Strict(Rpc):
        def call(self, model, method, args=None, kwargs=None, write=False):
            if method == "name_search" and (kwargs.get("domain") or kwargs.get("args")):
                return []                                              # the domain of the field keeps it out of the choices
            return super().call(model, method, args, kwargs, write)

    s = sim(Strict())
    found = s.set("partner_id", "Azure")
    assert codes(found) == ["not_selectable"] and "partner_id" in s.unresolved and "Azure" in found[0]["message"]
    assert codes(s.set("partner_id", "Nobody")) == []                  # a name that exists nowhere: nothing to say



def test_x2many_commands_in_the_first_onchange_answer_become_rows_not_a_crash():
    """Odoo answers the opening onchange with commands ([[6, 0, ids]], [[0, 0, vals]]) for x2many fields it fills by default."""
    from tests.ui.forms.test_form_lines import VIEW as ORDER_VIEW, OrderRpc
    form = FormSim(OrderRpc(), "sale.order", ORDER_VIEW)
    rows = form._plain("order_line", [[0, "virtual_1", {}], [4, 7, False]], current=None)
    assert isinstance(rows, LineSet) and set(rows.ids()) == {"virtual_1", 7}
    assert set(form._plain("order_line", [[6, 0, [3, 4]]], current=None).ids()) == {3, 4}
