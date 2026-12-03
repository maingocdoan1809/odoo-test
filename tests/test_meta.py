import pytest

from oqa.odoo import meta
from oqa.odoo.rpc import RpcError


def test_modifiers_17_expressions():
    v = {"state": "draft", "partner_id": [7, "Azure"], "record_type_id": False, "lines": [1, 2]}
    assert meta.evaluate("state != 'draft'", v) is False
    assert meta.evaluate("not record_type_id", v) is True
    assert meta.evaluate("partner_id and state == 'draft'", v) is True
    assert meta.evaluate("state in ('done', 'cancel')", v) is False
    assert meta.evaluate("len(lines) > 1", v) is True
    assert meta.evaluate("context.get('hide')", v, context={"hide": 1}) is True
    assert meta.evaluate("parent.state == 'x'", v, parent={"state": "x"}) is True


def test_unknown_is_none_not_false():
    assert meta.evaluate("missing_field == 1", {}) is None
    assert meta.evaluate("state == 'a' or missing", {"state": "a"}) is True        # short-circuit still answers
    assert meta.evaluate("state == 'b' and missing", {"state": "a"}) is False


def test_constants_and_legacy_domains():
    assert meta.evaluate("1", {}) is True and meta.evaluate("0", {}) is False and meta.evaluate("", {}) is False
    assert meta.evaluate("[('state', '=', 'draft')]", {"state": "draft"}) is True
    assert meta.evaluate("['|', ('state', '=', 'x'), ('state', '=', 'draft')]", {"state": "draft"}) is True


def test_why_names_the_expression_and_values():
    f = {"name": "subject", "readonly": "not record_type_id", "invisible": False}
    assert "readonly because `not record_type_id`" in meta.why(f, {"record_type_id": False})
    assert meta.why(f, {"record_type_id": 3}) == ""


ARCH = """<form><header><button name="action_confirm" string="Confirm" invisible="state != 'draft'"/></header>
<sheet><field name="no" readonly="1" invisible="1"/><field name="name" required="1"/><field name="no"/>
<field name="line_ids"><list><field name="product_id"/></list></field>
<field name="state" widget="statusbar"/><field name="old" attrs="{'invisible': [('state','=','done')]}"/></sheet></form>"""


def test_parse_arch_keeps_usable_duplicate_and_skips_x2many_columns():
    info = {"name": {"string": "Name", "type": "char"}, "no": {"string": "Number", "type": "char", "readonly": True}}
    v = meta.parse_arch(ARCH, info)
    names = [f["name"] for f in v["fields"]]
    assert names.count("no") == 1 and "product_id" not in names
    no = next(f for f in v["fields"] if f["name"] == "no")
    assert no["invisible"] in (False, None, "", "0")                   # the visible occurrence wins
    assert v["buttons"][0] == {"name": "action_confirm", "type": "", "label": "Confirm", "invisible": "state != 'draft'"}
    old = next(f for f in v["fields"] if f["name"] == "old")
    assert old["invisible"] == "[('state', '=', 'done')]"


def test_describe_is_compact():
    info = {"name": {"string": "Name", "type": "char"}}
    scr = {"name": "Orders", "xmlid": "m.a", "model": "x.y", "views": {"form": meta.parse_arch(ARCH, info)}}
    text = meta.describe(scr, {"name"})
    assert "- name | Name | char | required" in text and "action_confirm" in text


def test_hidden_group_hides_its_fields():
    arch = """<form><sheet><group invisible="not record_type"><field name="subject"/></group>
    <page invisible="state == 'done'"><div invisible="x"><field name="note" invisible="y"/></div></page></sheet></form>"""
    v = meta.parse_arch(arch)
    f = {x["name"]: x for x in v["fields"]}
    assert f["subject"]["invisible"] == "not record_type"
    assert set(f['note']['invisible'].split(' or ')) == {'(y)', '(x)', "(state == 'done')"}
    assert "invisible because `not record_type`" in meta.why(f["subject"], {"record_type": False})


def test_field_in_two_places_is_hidden_only_when_both_are():
    arch = """<form><div invisible="id == False"><field name="subject"/></div>
    <div invisible="id != False"><div invisible="not rt"><field name="subject"/></div></div></form>"""
    f = meta.parse_arch(arch)["fields"][0]
    assert meta.evaluate(f["invisible"], {"id": False, "rt": False}) is True
    assert meta.evaluate(f["invisible"], {"id": False, "rt": "01"}) is False
    assert meta.evaluate(f["invisible"], {"id": 5, "rt": False}) is False


def test_field_domain_is_shown_to_the_agent():
    arch = """<form><field name="partner_id" domain="[('company_id', '=', company_id)]"/></form>"""
    info = {"partner_id": {"string": "Contact", "type": "many2one", "relation": "res.partner"}}
    scr = {"name": "T", "xmlid": "m.a", "model": "x", "views": {"form": meta.parse_arch(arch, info)}}
    assert "choices limited by `[('company_id', '=', company_id)]`" in meta.describe(scr, {"partner_id"})


def test_sitemap_can_show_model_fields_when_odoo_cannot_build_view():
    class BrokenView:
        major = 19

        def action(self, xmlid):
            return {"id": 300, "name": "Dashboards", "res_model": "spreadsheet.dashboard.group", "view_mode": "form"}

        def get_views(self, model, views):
            raise RpcError("Odoo refused get_views: 74")

        def fields(self, model):
            return {"name": {"string": "Name", "type": "char", "required": True}}

    odoo = BrokenView()
    with pytest.raises(RpcError, match="get_views: 74"):
        meta.screen(odoo, "dashboard.action")
    screen = meta.screen(odoo, "dashboard.action", include_model_fields_on_error=True)
    assert screen["views"] == {}
    assert screen["view_error"] == "Odoo refused get_views: 74"
    assert screen["model_fields"] == [{"name": "name", "label": "Name", "string": "Name", "type": "char", "required": True}]
