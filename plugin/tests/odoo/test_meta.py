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


def test_relational_field_uses_the_model_domain_unless_the_view_supplies_one():
    domain = [["active", "=", True]]
    info = {"record_id": {"type": "many2one", "relation": "x.record", "domain": domain}}
    arch = '<form><field name="record_id"/></form>'
    field, = meta.parse_arch(arch, info)["fields"]
    assert field["relation"] == "x.record"
    assert field["domain"] == domain
    overridden, = meta.parse_arch('<form><field name="record_id" domain="[]"/></form>', info)["fields"]
    assert overridden["domain"] == "[]"


def test_describe_is_compact():
    info = {"name": {"string": "Name", "type": "char"}}
    scr = {"name": "Orders", "xmlid": "m.a", "model": "x.y", "views": {"form": meta.parse_arch(ARCH, info)}}
    text = meta.describe(scr, {"name"})
    assert "| name | Name | char | Form | required |" in text and "action_confirm" in text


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


def test_embedded_views_use_the_related_models_own_fields_and_domain():
    arch = """<form><field name="line_ids"><list>
        <field name="tax_ids" domain="[('company_id', '=', parent.company_id)]"/>
        <field name="price_unit"/>
    </list></field></form>"""
    parent = {"line_ids": {"type": "one2many", "relation": "invoice.line"}}
    child = {"tax_ids": {"string": "Taxes", "type": "many2many", "relation": "account.tax"},
             "price_unit": {"string": "Price", "type": "float"}}
    form = meta.parse_arch(arch, parent, related_fields={"invoice.line": child}.__getitem__)
    line, = form["fields"]
    tax, price = line["subviews"]["list"]["fields"]
    assert tax["relation"] == "account.tax" and tax["domain"] == "[('company_id', '=', parent.company_id)]"
    assert price["type"] == "float"
    screen = {"name": "Invoices", "xmlid": "m.a", "model": "invoice", "views": {"form": form}}
    assert "line_ids.tax_ids | Taxes | many2many -> account.tax" in meta.describe(screen)


def test_embedded_kanban_type_and_fields_are_explicit_in_sitemap_context():
    parent = {"child_ids": {"type": "one2many", "relation": "res.partner"}}
    child = {"name": {"type": "char", "string": "Name"}}
    form = meta.parse_arch('<form><field name="child_ids" add-label="Add Contact">'
                           '<kanban><field name="name"/></kanban><form><field name="name"/></form></field></form>',
                           parent, related_fields={"res.partner": child}.__getitem__)
    scr = {"name": "Customers", "xmlid": "contacts.action", "model": "res.partner", "views": {"form": form}}
    text = meta.describe(scr)
    assert "| child_ids | Add Contact | Form | Kanban add dialog:" in text
    assert text.count("child_ids.name | Name | char") == 1
    assert "Form / child_ids kanban, Form / child_ids form | -" in text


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


def test_notebooks_keep_fields_under_each_tab_of_multiple_and_nested_notebooks():
    form = meta.parse_arch("""<form><field name="outside"/>
        <notebook name="first"><page name="summary" string="Details"><field name="shared"/>
            <notebook name="nested"><page name="inner" string="Nested"><field name="inner_only"/></page></notebook>
        </page><page name="other" string="Other"><field name="only_first"/></page></notebook>
        <notebook name="second" invisible="state == 'done'">
            <page name="details" string="Details"><group><field name="shared"/><field name="only_second"/></group></page>
        </notebook>
    </form>""")
    first, second = form["notebooks"]
    assert [first["name"], second["name"]] == ["first", "second"]
    assert [f["name"] for f in first["pages"][0]["fields"]] == ["shared"]
    assert [f["name"] for f in second["pages"][0]["fields"]] == ["shared", "only_second"]
    nested, = first["pages"][0]["notebooks"]
    assert nested["pages"][0]["fields"][0]["name"] == "inner_only"
    assert second["pages"][0]["invisible"] == "state == 'done'"
    assert [f["name"] for f in form["fields"]].count("shared") == 1
    text = meta.describe({"name": "Orders", "xmlid": "x.action", "model": "x.order", "views": {"form": form}})
    assert "Form / second / Details [details]" in text and "inner_only" in text
    assert any("first / Details [summary]" in row and "hidden if" not in row for row in text.splitlines() if "| shared |" in row)
    assert any("second / Details [details]" in row and "hidden if" in row for row in text.splitlines() if "| shared |" in row)


def test_field_table_groups_equal_locations_but_keeps_form_and_tab_access():
    form = meta.parse_arch("""<form><field name="name" required="1"/>
        <notebook name="info"><page string="Contact"><field name="name" readonly="1"/>
          <field name="line_ids"><form><field name="name" required="1"/></form></field>
        </page><page string="Duplicate"><field name="name" readonly="1"/></page></notebook>
        </form>""", {
            "name": {"type": "char", "string": "Name"},
            "line_ids": {"type": "one2many", "relation": "x.line", "string": "Lines"},
        }, related_fields=lambda model: {"name": {"type": "char", "string": "Name"}})
    scr = {"name": "Example", "xmlid": "x.action", "model": "x", "views": {"form": form}, "new_visible": ["name"]}
    assert "line_ids.name" not in meta.describe(scr, {"name"})
    rendered = meta.describe(scr, {"name", "line_ids.name"})
    assert "| name | Name | char | Form (New) | required |" in rendered
    assert "| name | Name | char | Form / info / Contact (New), Form / info / Duplicate (New) | read-only |" in rendered
    assert "| line_ids.name | Name | char | Form / info / Contact / Lines form | required |" in rendered


def test_an_operator_or_field_the_evaluator_cannot_judge_is_unknown_never_false():
    assert meta.evaluate("[('name', 'ilike', 'x')]", {"name": "xyz"}) is None
    assert meta.evaluate("[('state', 'child_of', 3)]", {"state": 3}) is None
    assert meta.evaluate("[('missing', '=', 1)]", {}) is None
    assert meta.evaluate("[('qty', '>', 1)]", {"qty": "many"}) is None             # a type clash is unknown, not False
    assert meta.evaluate("[('state', '=', 'a'), ('kind', '=', 'b')]", {"state": "a", "kind": "b"}) is True


def test_names_of_the_context_are_visible_as_names_like_odoos_form():
    today = meta.date.today().strftime("%Y-%m-%d")
    assert meta.evaluate(f"date_from > '2000-01-01' and current_date == '{today}'", {"date_from": "2020-01-01"}) is True


def test_action_view_modes_and_screen_expose_initial_view_and_kanban_can_open():
    assert meta.action_view_modes({
        "views": [[False, "kanban"], [False, "tree"], [False, "form"]],
        "view_mode": "list,form,hierarchy",
    }) == ["kanban", "list", "form", "hierarchy"]
    assert meta.action_view_modes({"view_mode": "tree,form"}) == ["list", "form"]

    class FakeOdoo:
        major = 19

        def action(self, xmlid):
            return {
                "id": 434, "name": "Departments", "res_model": "hr.department",
                "view_mode": "kanban,list,form",
                "views": [[False, "kanban"], [False, "list"], [False, "form"], [False, "hierarchy"]],
            }

        def get_views(self, model, views):
            return {"views": {
                "kanban": {"id": 1055, "arch": '<kanban can_open="0"><templates><t t-name="card"><a type="open"><field name="name"/></a></t></templates></kanban>'},
                "list": {"id": 1056, "arch": '<list><field name="name"/></list>'},
                "form": {"id": 1057, "arch": '<form><field name="name"/></form>'},
                "search": {"id": 1058, "arch": '<search><field name="name"/></search>'},
            }}

        def fields(self, model):
            return {"name": {"string": "Department Name", "type": "char", "required": True}}

        def call(self, model, method, args=None, kwargs=None):
            return {}

    scr = meta.screen(FakeOdoo(), "hr.hr_department_kanban_action")
    assert scr["default_view"] == "kanban"
    assert scr["view_modes"] == ["kanban", "list", "form", "hierarchy"]
    assert scr["views"]["kanban"]["attrs"]["can_open"] == "0"
    rendered = meta.describe(scr)
    assert "opens in kanban (kanban, list, form, hierarchy)" in rendered
    assert "Kanban: can_open=0" in rendered
    assert meta.evaluate("id", {}) is None
    assert meta.evaluate("id", {}, context={"id": 5}) is True
    assert meta.evaluate("active_model == 'sale.order'", {}, context={"active_model": "sale.order"}) is True
