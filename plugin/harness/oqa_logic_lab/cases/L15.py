def test(o, data):
    with o.step(1, "Open Orders"):
        o.open("oqa_logic_lab.action_orders")
        o.expect_visible(view="records")
    with o.step(2, "Choose the customer and one of its contacts"):
        o.new()
        o.form.set(partner_id="Azure Interior", contact_id="Azure Contact One")
        o.expect_field("contact_id", contains="Azure Contact One")
