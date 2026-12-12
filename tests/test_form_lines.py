"""One2many rows in the form simulation, on a quotation-like form with an editable lines table (real 17+ XML through parse_arch):
rows travel as create/update commands like Form's O2MValue, the parent's onchange fills the row and the totals."""
import pytest

from oqa.odoo import meta
from oqa.odoo.formlines import LineSet
from oqa.odoo.formplan import plan
from oqa.odoo.formsim import FormSim
from oqa.ui.shadow import Shadow
from types import SimpleNamespace

ARCH = """<form><sheet>
<field name="partner_id" required="1"/>
<field name="state"/>
<field name="order_line" readonly="state in ['cancel']">
  <list editable="bottom">
    <field name="product_id" domain="[('sale_ok', '=', True)]" readonly="parent.state in ['sale', 'done']" required="1"/>
    <field name="name"/>
    <field name="product_uom_qty" required="1"/>
    <field name="price_unit" readonly="qty_invoiced &gt; 0"/>
    <field name="discount" column_invisible="not parent.partner_id"/>
    <field name="qty_invoiced" column_invisible="1"/>
    <field name="price_subtotal"/>
  </list>
</field>
<field name="amount_total"/>
</sheet></form>"""
INFO = {
    "partner_id": {"type": "many2one", "relation": "res.partner", "string": "Customer"},
    "state": {"type": "selection", "string": "Status", "selection": [["draft", "Quotation"], ["sale", "Sales Order"], ["cancel", "Cancelled"]]},
    "order_line": {"type": "one2many", "relation": "sale.order.line", "string": "Lines"},
    "amount_total": {"type": "monetary", "string": "Total"}}
LINE = {"product_id": {"type": "many2one", "relation": "product.product", "string": "Product"}, "name": {"type": "text", "string": "Description"},
        "product_uom_qty": {"type": "float", "string": "Qty"}, "price_unit": {"type": "float", "string": "Unit Price"},
        "discount": {"type": "float", "string": "Disc.%"}, "qty_invoiced": {"type": "float", "string": "Invoiced"},
        "price_subtotal": {"type": "monetary", "string": "Subtotal"}}
VIEW = meta.parse_arch(ARCH, INFO, "form", related_fields=lambda model: LINE)
PRODUCTS = {11: ("Desk", 100.0), 12: ("Lamp", 25.0), 13: ("Draft Item", 5.0)}


class OrderRpc:
    """Odoo for sale.order: a new row takes its description and price from the product; totals follow the rows."""
    user_context = {}
    major = 18

    def __init__(self):
        self.calls = []
        self.rows = {}

    def call(self, model, method, args=None, kwargs=None, write=False):
        self.calls.append((model, method, args, kwargs))
        if method == "onchange":
            payload, names = args[1], args[2]
            if not names:
                return {"value": {"state": "draft", "partner_id": 7, "order_line": [], "amount_total": 0.0}}
            if names == ["order_line"]:
                updates, total = [], 0.0
                for cmd in payload["order_line"]:
                    code, rid, vals = cmd[0], cmd[1], cmd[2]
                    row = self.rows.setdefault(rid, {})
                    row.update(vals)
                    if "product_id" not in row:
                        continue
                    name, price = PRODUCTS[row["product_id"]]
                    row.update(name=name, price_unit=row.get("price_unit") or price)
                    row["price_subtotal"] = row["price_unit"] * row.get("product_uom_qty", 1.0)
                    total += row["price_subtotal"]
                    updates.append([1, rid, {"name": row["name"], "price_unit": row["price_unit"], "price_subtotal": row["price_subtotal"]}])
                return {"value": {"order_line": updates, "amount_total": total}}
            return {}
        if method == "name_search":
            return [[i, n] for i, (n, _) in PRODUCTS.items() if kwargs["name"].casefold() in n.casefold()] \
                if model == "product.product" else [[7, "Azure Interior"]]
        if method == "search_count":
            ids = [leaf[2] for leaf in args[0] if leaf[0] == "id"]
            return 0 if ids == [13] else 1
        raise AssertionError(method)


def sim(**kw):
    return FormSim(OrderRpc(), "sale.order", VIEW, **kw).open()


def codes(found):
    return [f["code"] for f in found]


def test_the_table_columns_come_from_the_rows_the_web_client_edits():
    s = sim()
    assert set(s._sub("order_line")) == set(LINE) and isinstance(s.values["order_line"], LineSet)
    assert s.values["partner_id"] == 7 and s.values["amount_total"] == 0.0


def test_adding_a_row_sends_a_create_command_and_merges_the_row_defaults_and_the_totals():
    s = sim()
    out = s.add_line("order_line", {"product_id": "Desk", "product_uom_qty": 2})
    assert out == []
    sent = [c for c in s.rpc.calls if c[1] == "onchange"][-1][2]
    command = sent[1]["order_line"][0]
    assert sent[2] == ["order_line"] and command[0] == 0 and command[1].startswith("virtual_")
    assert command[2] == {"product_id": 11, "product_uom_qty": 2.0}
    row = s.values["order_line"].vals(s.values["order_line"].ids()[0])
    assert row["name"] == "Desk" and row["price_unit"] == 100.0 and row["price_subtotal"] == 200.0
    assert s.values["amount_total"] == 200.0 and "amount_total" in s.moved
    assert s.drift({"amount_total": "200.00"}) == [] and [f["field"] for f in s.drift({"amount_total": "150.00"})] == ["amount_total"]


def test_editing_a_row_sends_an_update_of_the_changed_values_only():
    s = sim()
    s.add_line("order_line", {"product_id": "Desk", "product_uom_qty": 1})
    s.add_line("order_line", {"product_id": "Lamp", "product_uom_qty": 4})
    assert s.values["amount_total"] == 200.0
    assert s.set_line("order_line", 1, {"product_uom_qty": 2}) == []
    assert s.values["amount_total"] == 150.0
    commands = [c for c in s.rpc.calls if c[1] == "onchange"][-1][2][1]["order_line"]
    assert [c[0] for c in commands] == [0, 0] and all(c[1].startswith("virtual_") for c in commands)
    assert commands[1][2]["product_uom_qty"] == 2.0


def test_what_a_row_column_refuses_is_reported_like_forms_row_form_does():
    s = sim()
    assert codes(s.add_line("order_line", {"qty_invoiced": 1})) == ["set_hidden"]                    # column_invisible="1"
    s.values["partner_id"] = False
    assert codes(s.add_line("order_line", {"discount": 5})) == ["set_hidden"]                       # not parent.partner_id
    s.values["partner_id"], s.values["state"] = 7, "sale"
    assert codes(s.add_line("order_line", {"product_id": "Desk"})) == ["set_readonly"]              # parent.state in ['sale', 'done']
    assert codes(s.add_line("order_line", {"colour": "red"})) == ["not_in_view"]
    assert codes(s.add_line("nope", {})) == ["not_in_view"]
    s.values["state"] = "cancel"
    assert "set_readonly" in codes(s.add_line("order_line", {"product_id": "Desk"}))                # the table itself is locked


def test_a_product_outside_the_columns_domain_and_a_missing_required_cell_are_findings():
    s = sim()
    out = s.add_line("order_line", {"product_id": 13})
    assert codes(out) == ["not_selectable"] and out[0]["field"] == "order_line.product_id" and out[0]["domain"] == [["sale_ok", "=", True]]
    s2 = sim()
    s2.add_line("order_line", {"name": "just a note"})                                                # product and quantity are required
    missing = s2.missing_required()
    assert [f["field"] for f in missing] == ["order_line.product_id", "order_line.product_uom_qty"] and "Row 1" in missing[0]["message"]
    s3 = sim()
    s3.add_line("order_line", {"product_id": "Desk", "product_uom_qty": 1})
    assert s3.missing_required() == []


def test_a_row_that_is_not_there_is_reported():
    s = sim()
    assert codes(s.set_line("order_line", 0, {"product_uom_qty": 1})) == ["no_such_line"]


def test_a_saved_order_reads_its_rows_and_updates_them_by_id():
    class Saved(OrderRpc):
        def call(self, model, method, args=None, kwargs=None, write=False):
            if method == "web_read":
                self.calls.append((model, method, args, kwargs))
                return [{"id": 5, "partner_id": {"id": 7, "display_name": "Azure Interior"}, "state": "draft", "amount_total": 100.0,
                         "order_line": [{"id": 31, "product_id": {"id": 11, "display_name": "Desk"}, "product_uom_qty": 1.0,
                                         "price_unit": 100.0, "price_subtotal": 100.0, "name": "Desk", "discount": 0.0, "qty_invoiced": 0.0}]}]
            return super().call(model, method, args, kwargs, write)

    rpc = Saved()
    rpc.rows[31] = {"product_id": 11}
    s = FormSim(rpc, "sale.order", VIEW, record_id=5).open()
    assert s.values["order_line"].ids() == [31] and s.values["order_line"].vals(31)["product_id"] == 11
    assert s.names["product.product", 11] == "Desk"
    assert [c for c in rpc.calls if c[1] == "web_read"][0][3]["specification"]["order_line"]["fields"]["product_id"] == {"fields": {"display_name": {}}}
    s.set_line("order_line", 0, {"product_uom_qty": 3})
    sent = [c for c in rpc.calls if c[1] == "onchange"][-1][2]
    assert sent[0] == [5] and sent[1] == {"order_line": [[1, 31, {"product_uom_qty": 3.0}]]}        # an existing row: its edit only
    assert s.values["amount_total"] == 300.0


def test_plan_applies_row_steps_in_order():
    out = plan(OrderRpc(), "sale.order", VIEW, [("+order_line", {"product_id": "Desk", "product_uom_qty": 2}),
                                                ("~order_line:0", {"product_uom_qty": 3})])
    assert [s["set"] for s in out["steps"]] == ["+order_line", "~order_line:0"] and out["steps"][1]["moved"] == ["amount_total"]
    assert out["fields"]["amount_total"]["value"] == 300.0 and out["fields"]["order_line"]["value"][0]["price_subtotal"] == 300.0
    assert out["required_missing"] == []


def test_line_set_commands_follow_forms_o2m_value():
    lines = LineSet([{"id": 1, "a": 1}, {"id": 2, "a": 2}])
    lines.update(1, {"a": 9})
    lines.rows.pop(2)
    vid = lines.create({"a": 5})
    assert lines.commands() == [[1, 1, {"a": 9}], [0, vid, {"a": 5}], [2, 2, False]]
    many = LineSet([3], many2many=True)
    many.rows.pop(3)
    many.apply([[4, 8, False]])
    assert many.commands() == [[4, 8, False], [3, 3, False]]


def test_the_shadow_follows_a_whole_table_edit_beside_the_run():
    from oqa.ui.widgets import Form
    shown = {"amount_total": "200.00", "partner_id": "Azure Interior"}
    o = SimpleNamespace(model="sale.order", rpc=OrderRpc(), current={"n": 3}, log={"steps": []}, page=SimpleNamespace(url="http://odoo/new"),
                        _form_meta=lambda: VIEW, form=SimpleNamespace(row=None, record_id=lambda: None, values=lambda: dict(shown)))
    o.shadow = Shadow(o)
    o.shadow.after_line("order_line", {"product_id": "Desk", "product_uom_qty": 2}, True, None)
    assert not o.log.get("findings")
    shown["amount_total"] = "999.00"
    o.shadow.after_line("order_line", {"product_uom_qty": 2}, False, 0)
    assert [(f["code"], f["field"]) for f in o.log["findings"]] == [("onchange_drift", "amount_total")]
    form = Form(SimpleNamespace(shadow=o.shadow))
    assert form.row is None


def test_filling_a_row_feeds_the_shadow_after_the_fields_are_set():
    from unittest.mock import MagicMock
    from oqa.ui.lines import Lines
    form = MagicMock()
    form.row, form.row_table = None, None
    lines = Lines(form)
    assert lines._fill("order_line", MagicMock(), {"product_uom_qty": 2}, None, new=True) is lines
    form.set.assert_called_once_with(product_uom_qty=2)
    form._shadow.assert_called_once_with("after_line", "order_line", {"product_uom_qty": 2}, True, None)
    form._shadow.reset_mock()
    lines._fill("order_line", MagicMock(), {"product_uom_qty": 3}, None, index=1)
    form._shadow.assert_called_once_with("after_line", "order_line", {"product_uom_qty": 3}, False, 1)
