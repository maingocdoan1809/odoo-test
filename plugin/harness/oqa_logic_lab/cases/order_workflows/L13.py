def test(o, data):
    with o.step(1, "Open Service Orders"):
        o.open("oqa_logic_lab.action_service_orders")
        o.expect_visible(view="records")
    with o.step(2, "Give a discount above 20 percent"):
        o.new()
        o.form.set(discount_pct=21)
        o.expect_field_state("note", required=True)
    with o.step(3, "Lower the discount to 20 percent"):
        o.form.set(discount_pct=20)
        o.expect_field_state("note", required=False)
