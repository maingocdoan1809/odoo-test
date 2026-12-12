def test(o, data):
    with o.step(1, "Open Orders"):
        o.open("oqa_logic_lab.action_orders")
        o.expect_visible(view="records")
    with o.step(2, "Add a line of three desks"):
        o.new()
        o.form.set(partner_id="Azure Interior")
        o.form.lines.add("line_ids", product_id="Lab Desk", qty=3)
        o.expect_line("line_ids", row=0, name="Lab Desk", price_unit=450, subtotal=1350)
        o.expect_field("amount_total", equals=1350)
    with o.step(3, "The big order asks for an approval note"):
        o.expect_field_state("approval_note", visible=True)
