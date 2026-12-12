def test(o, data):
    with o.step(1, "Open Orders"):
        o.open("oqa_logic_lab.action_orders")
        o.expect_visible(view="records")
    with o.step(2, "Check that Origin is not shown on a new draft order"):
        o.new()
        o.expect_absent(field="origin")
