def test(o, data):
    with o.step(1, "Open Orders"):
        o.open("oqa_logic_lab.action_orders")
        o.expect_visible(view="records")
    with o.step(2, "Add a goods line, then change the kind to Subscription"):
        o.new()
        o.form.set(partner_id="Plain Customer")
        o.form.lines.add("line_ids", product_id="Lab Chair", qty=1)
        o.form.set(kind="Subscription")
        o.expect_text("Lines were picked for goods", within="dialog")
        o.dialog.click("Close", section="footer")
        o.expect_field("kind", equals="Subscription")
