def test(o, data):
    with o.step(1, "Open Orders"):
        o.open("oqa_logic_lab.action_orders")
        o.expect_visible(view="records")
    with o.step(2, "Make it a service order with the Consulting category"):
        o.new()
        o.form.set(kind="Service", category_id="Consulting")
        o.expect_field("category_id", equals="Consulting")
    with o.step(3, "Change the kind back to Goods"):
        o.form.set(kind="Goods")
        o.expect_field("category_id", empty=True)
