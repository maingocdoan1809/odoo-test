def test(o, data):
    with o.step(1, "Open Orders"):
        o.open("oqa_logic_lab.action_orders")
        o.expect_visible(view="records")
    with o.step(2, "Add a product that is not for sale"):
        o.new()
        o.form.set(partner_id="Plain Customer")
        o.form.lines.add("line_ids", product_id="Lab Retired Lamp", qty=1)
        o.expect_line("line_ids", row=0, name="Lab Retired Lamp")
