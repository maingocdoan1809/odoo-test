def test(o, data):
    with o.step(1, "Open Orders"):
        o.open("oqa_logic_lab.action_orders")
        o.expect_visible(view="records")
    with o.step(2, "Save a goods order for a customer that requires a PO"):
        o.new()
        o.form.set(partner_id="Azure Interior")
        o.form.lines.add("line_ids", product_id="Lab Chair", qty=1)
        o.form.save()
        o.expect_field("partner_id", equals="Azure Interior")
