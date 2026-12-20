def test(o, data):
    with o.step(1, "Open Orders"):
        o.open("oqa_logic_lab.action_orders")
        o.expect_visible(view="records")
    with o.step(2, "Start a new order and fill Origin"):
        o.new()
        o.form.set(origin=data.key("origin"))
        o.expect_field("origin", equals=data.key("origin"))
