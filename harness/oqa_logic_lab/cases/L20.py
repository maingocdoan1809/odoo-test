def test(o, data):
    with o.step(1, "Open Orders"):
        o.open("oqa_logic_lab.action_orders")
        o.expect_visible(view="records")
    with o.step(2, "Add a line with quantity zero"):
        o.new()
        o.form.set(partner_id="Plain Customer")
        o.form.lines.add("line_ids", product_id="Lab Chair", qty=0)
        o.expect_line("line_ids", row=0, name="Lab Chair")
    with o.step(3, "Save and see the refusal"):
        o.form.save(expect_error=True)
        o.expect_text("Quantity must be greater than zero", within="dialog")
