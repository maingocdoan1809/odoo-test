def test(o, data):
    with o.step(1, "Open Orders"):
        o.open("oqa_logic_lab.action_orders")
        o.expect_visible(view="records")
    with o.step(2, "Make the order a Subscription"):
        o.new()
        o.form.set(kind="Subscription")
        o.expect_field("kind", equals="Subscription")
    with o.step(3, "Check that Tags are not shown"):
        o.expect_absent(field="tag_ids")
