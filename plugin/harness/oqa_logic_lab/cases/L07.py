def test(o, data):
    with o.step(1, "Open Orders"):
        o.open("oqa_logic_lab.action_orders")
        o.expect_visible(view="records")
    with o.step(2, "Choose a Contact of the customer"):
        o.new()
        o.form.set(contact_id="Azure Contact One")
        o.expect_field("contact_id", equals="Azure Contact One")
