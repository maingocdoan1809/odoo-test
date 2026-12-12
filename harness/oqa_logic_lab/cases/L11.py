def test(o, data):
    with o.step(1, "Open Service Orders"):
        o.open("oqa_logic_lab.action_service_orders")
        o.expect_visible(view="records")
    with o.step(2, "Start a service order for a customer that requires a PO"):
        o.new()
        o.form.set(partner_id="Azure Interior")
        o.expect_field("kind", equals="Service")
        o.expect_field_state("po_ref", required=True)
    with o.step(3, "Fill the PO, the dates and a line, then save"):
        o.form.set(po_ref=data.key("po"), service_start=data.date(1), service_end=data.date(10))
        o.form.lines.add("line_ids", product_id="Lab Consulting Hour", qty=2)
        o.form.save()
        o.expect_field("po_ref", equals=data.key("po"))
        o.expect_field("service_end", equals=data.format_date(data.date(10)))
