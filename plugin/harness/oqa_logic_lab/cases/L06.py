def test(o, data):
    with o.step(1, "Open Orders"):
        o.open("oqa_logic_lab.action_orders")
        o.expect_visible(view="records")
    with o.step(2, "Enter the Service Start date"):
        o.new()
        o.form.set(service_start=data.date(1))
        o.expect_field("service_start", equals=data.format_date(data.date(1)))
