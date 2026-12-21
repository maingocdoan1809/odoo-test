def test(o, data):
    with o.step(1, "Open Orders"):
        o.open("oqa_logic_lab.action_orders")
        o.expect_visible(view="records")
    with o.step(2, "Enter a Discount % on the order"):
        o.new()
        o.form.set(discount_pct=15)
        o.expect_field("discount_pct", equals=15)
