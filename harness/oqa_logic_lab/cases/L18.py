def test(o, data):
    with o.step(1, "Open Service Orders"):
        o.open("oqa_logic_lab.action_service_orders")
        o.expect_visible(view="records")
    with o.step(2, "Add a service product line"):
        o.new()
        o.form.set(partner_id="Azure Interior")
        o.form.lines.add("line_ids", product_id="Lab Workshop Day", qty=1)
        o.expect_line("line_ids", row=0, name="Lab Workshop Day", price_unit=800)
