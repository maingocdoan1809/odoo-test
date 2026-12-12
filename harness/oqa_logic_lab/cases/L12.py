def test(o, data):
    with o.step(1, "Open Service Orders"):
        o.open("oqa_logic_lab.action_service_orders")
        o.expect_visible(view="records")
    with o.step(2, "Fill a service order whose end date is before its start date"):
        o.new()
        o.form.set(partner_id="Azure Interior", po_ref=data.key("po"), service_start=data.date(10), service_end=data.date(1))
        o.form.lines.add("line_ids", product_id="Lab Consulting Hour", qty=1)
        o.expect_field("service_end", equals=data.format_date(data.date(1)))
    with o.step(3, "Save and see the refusal"):
        o.form.save(expect_error=True)
        o.expect_text("Service end must not be before service start", within="dialog")
