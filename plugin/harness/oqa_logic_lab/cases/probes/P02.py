def test(o, data):
    with o.step(1, "Open Orders"):
        o.open("oqa_logic_lab.action_orders")
        o.expect_visible(view="records")
    with o.step(2, "Create and confirm an order"):
        o.new()
        o.form.set(partner_id="Plain Customer")
        o.form.lines.add("line_ids", product_id="Lab Chair", qty=1)
        o.form.save()
        o.click(name="action_confirm")
        o.expect_status("state", "Confirmed")
    with o.step(3, "Change the unit price of the confirmed line"):
        o.form.lines.set("line_ids", row=0, price_unit=5)
        o.expect_line("line_ids", row=0, price_unit=5)
