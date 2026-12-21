def test(o, data):
    with o.step(1, "Open Orders"):
        o.open("oqa_logic_lab.action_orders")
        o.expect_visible(view="records")
    with o.step(2, "Create an order with one line and save"):
        o.new()
        o.form.set(partner_id="Plain Customer")
        o.form.lines.add("line_ids", product_id="Lab Chair", qty=1)
        o.form.save()
        o.expect_field("partner_id", equals="Plain Customer")
    with o.step(3, "Confirm the order"):
        o.click(name="action_confirm")
        o.expect_status("state", "Confirmed")
    with o.step(4, "Change the Customer of the confirmed order"):
        o.form.set(partner_id="Blocked Co")
        o.expect_field("partner_id", equals="Blocked Co")
