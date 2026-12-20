"""Order and invoice totals in Odoo 17+: the form shows the `tax_totals` widget, not amount_untaxed / amount_total fields.

Session 20261205-085906-78b0 (O19-B07, B08): scripts kept checking amount_total and amount_untaxed, which the Odoo 19
sale order form does not render. The widget renders one row per subtotal (the first is the untaxed amount) and a final
`<span name="amount_total">` (account/static/src/components/tax_totals/tax_totals.xml).
"""
TOTALS = {
    "amount_untaxed": ".o_field_widget[name='tax_totals'] tbody tr:first-child td.o_list_monetary span",
    "amount_total": ".o_field_widget[name='tax_totals'] span[name='amount_total']",
}


def totals_cell(form, name):
    """The visible cell of the tax_totals widget that shows `name`, or None."""
    selector = TOTALS.get(name)
    if not selector:
        return None
    o = form.o
    found = o.visible(selector, o.scope(), timeout=0)
    if not found and o.notebook.reveal("tax_totals"):
        found = o.visible(selector, o.scope())
    return found[0] if len(found) == 1 else None
