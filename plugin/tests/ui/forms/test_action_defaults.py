from oqa.odoo import meta

ARCH = """<form><sheet>
  <field name="move_type" invisible="1"/>
  <field name="date" invisible="move_type in ('out_invoice', 'in_invoice')"/>
  <field name="invoice_date" invisible="move_type == 'entry'"/>
</sheet></form>"""


class Odoo:
    major = 19

    def __init__(self, context):
        self.context, self.seen = context, []

    def action(self, xmlid):
        return {"id": 1, "name": "Invoices", "res_model": "account.move", "view_mode": "form", "context": self.context}

    def get_views(self, model, views):
        return {"views": {"form": {"arch": ARCH, "id": 5}}, "models": {}}

    def fields(self, model):
        return {n: {"string": n, "type": "char"} for n in ("move_type", "date", "invoice_date")}

    def call(self, model, method, args, kwargs=None, write=False):
        self.seen.append((method, kwargs))
        ctx = (kwargs or {}).get("context") or {}
        if method == "onchange":
            return {"value": {"show_it": True}}                # a computed field only onchange knows
        return {"move_type": ctx.get("default_move_type", "entry")}


def test_new_visible_follows_the_defaults_of_the_action_context():
    plain = meta.screen(Odoo("{}"), "a.b")
    assert "date" in plain["new_visible"] and "invoice_date" not in plain["new_visible"]
    odoo = Odoo("{'search_default_out_invoice': 1, 'default_move_type': 'out_invoice'}")
    invoices = meta.screen(odoo, "a.b")
    assert "invoice_date" in invoices["new_visible"] and "date" not in invoices["new_visible"]
    assert odoo.seen[0][1] == {"context": {"default_move_type": "out_invoice"}}


def test_computed_fields_come_from_onchange_not_default_get():
    class Computed(Odoo):
        def get_views(self, model, views):
            arch = '<form><field name="show_it" invisible="1"/><field name="date" invisible="not show_it"/></form>'
            return {"views": {"form": {"arch": arch, "id": 6}}, "models": {}}

        def fields(self, model):
            return {n: {"string": n, "type": "char"} for n in ("show_it", "date")}

    assert "date" in meta.screen(Computed("{}"), "a.b")["new_visible"]
    broken = Computed("{}")
    broken.call = lambda model, method, args, kwargs=None, write=False: (_ for _ in ()).throw(RuntimeError("x")) if method == "onchange" else {}
    assert "date" not in meta.screen(broken, "a.b")["new_visible"]            # onchange refused: defaults only, no crash


def test_only_literal_default_entries_are_used():
    ctx = "{'default_a': 1, 'default_b': context_today(), 'search_default_c': 2, 'x': 3, 'default_d': 'z'}"
    assert meta.action_defaults({"context": ctx}) == {"default_a": 1, "default_d": "z"}
    assert meta.action_defaults({"context": "not python ("}) == {} and meta.action_defaults({}) == {}
