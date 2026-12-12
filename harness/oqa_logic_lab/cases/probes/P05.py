def test(o, data):
    with o.step(1, "Open Orders"):
        o.open("oqa_logic_lab.action_orders")
        o.expect_visible(view="records")
    with o.step(2, "Choose a contact, then change the customer"):
        o.new()
        o.form.set(partner_id="Azure Interior")
        o.expect_field_state("contact_id", visible=True)
        o.expect_column("discount", visible=True)
    with o.step(3, "Clear the customer"):
        o.form.set(partner_id="")
        o.expect_field_state("contact_id", visible=False)
        o.expect_column("discount", visible=False)
