"""A table row's own onchange (Odoo's O2MForm calls the row model's `onchange` when a column is typed), seen on the
oqa_logic_lab module: `product_id` -> `name`, `price_unit` is an `@api.onchange` of the line model, so the parent's onchange
alone never filled the row and the totals stayed 0 while the screen showed 1350."""
from oqa.odoo import meta
from oqa.odoo.formsim import FormSim

ARCH = """<form><sheet>
<field name="partner_id"/>
<field name="line_ids"><list editable="bottom">
  <field name="product_id"/><field name="name"/><field name="qty"/><field name="price_unit"/><field name="subtotal"/>
</list></field>
<field name="amount_total"/>
<field name="is_big" invisible="1"/>
<field name="approval_note" invisible="not is_big"/>
</sheet></form>"""
INFO = {"partner_id": {"type": "many2one", "relation": "res.partner", "string": "Partner"},
        "line_ids": {"type": "one2many", "relation": "x.line", "string": "Lines", "relation_field": "order_id"},
        "amount_total": {"type": "float", "string": "Total"}, "is_big": {"type": "boolean", "string": "Big"},
        "approval_note": {"type": "text", "string": "Approval"}}
LINE = {"product_id": {"type": "many2one", "relation": "x.product", "string": "Product"}, "name": {"type": "char", "string": "Name"},
        "qty": {"type": "float", "string": "Qty"}, "price_unit": {"type": "float", "string": "Price"},
        "subtotal": {"type": "float", "string": "Subtotal"}}
VIEW = meta.parse_arch(ARCH, INFO, "form", related_fields=lambda model: LINE)
PRODUCTS = {2: ("Desk", 450.0)}


class LabRpc:
    """Odoo for a form whose line model fills name and price in its own onchange; the parent only sums the rows it is sent."""
    user_context = {}
    major = 19

    def __init__(self):
        self.calls = []

    def fields(self, model):
        return {"line_ids": {"relation_field": "order_id"}}

    def call(self, model, method, args=None, kwargs=None, write=False):
        self.calls.append((model, method, args, kwargs))
        if method == "name_search":
            return [[i, n] for i, (n, _) in PRODUCTS.items() if kwargs["name"].casefold() in n.casefold()]
        assert method == "onchange"
        payload, names = args[1], args[2]
        if model == "x.line":
            assert "order_id" in payload                                   # the row's onchange gets its parent, like O2MForm
            if names == ["product_id"]:
                name, price = PRODUCTS[payload["product_id"]]
                return {"value": {"name": name, "price_unit": price}, "warning": {"title": "Row", "message": "chosen"}}
            return {}
        if names == ["line_ids"]:
            total = sum((c[2].get("price_unit", 0) * c[2].get("qty", 1)) for c in payload["line_ids"] if c[0] == 0)
            return {"value": {"amount_total": total, "is_big": total > 1000}}
        return {"value": {"amount_total": 0.0, "is_big": False} if not names else {}}


def test_the_row_model_fills_the_row_and_the_parent_totals_follow_what_the_screen_shows():
    s = FormSim(LabRpc(), "x.order", VIEW).open()
    out = s.add_line("line_ids", {"product_id": "Desk", "qty": 3})
    row = s.values["line_ids"].vals(s.values["line_ids"].ids()[0])
    assert row["name"] == "Desk" and row["price_unit"] == 450.0 and row["qty"] == 3.0
    assert s.values["amount_total"] == 1350.0 and s.values["is_big"] is True
    assert s.state("approval_note", "invisible") is False                        # shown on the big order, as on screen
    assert [f["code"] for f in out] == ["onchange_warning"] and "chosen" in out[0]["message"]


def test_a_value_typed_after_the_product_is_kept_and_an_edited_row_asks_its_model_again():
    s = FormSim(LabRpc(), "x.order", VIEW).open()
    s.add_line("line_ids", {"product_id": "Desk", "price_unit": 100, "qty": 2})
    rid = s.values["line_ids"].ids()[0]
    assert s.values["line_ids"].vals(rid)["price_unit"] == 100.0 and s.values["amount_total"] == 200.0
    s.set_line("line_ids", 0, {"qty": 5})
    assert s.values["amount_total"] == 500.0
