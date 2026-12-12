def test(o, data):
    with o.step(1, "Open Orders"):
        o.open("oqa_logic_lab.action_orders")
        o.expect_visible(view="records")
    with o.step(2, "Start a new order and write a Manager Note"):
        o.new()
        o.form.set(manager_note=data.key("note"))
        o.expect_field("manager_note", equals=data.key("note"))
