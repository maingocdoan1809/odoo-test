def test(o, data):
    with o.step(1, "Open Orders"):
        o.open("oqa_logic_lab.action_orders")
        o.expect_visible(view="records")
    with o.step(2, "Choose a customer with a credit block"):
        o.new()
        o.form.set(partner_id="Blocked Co")
        o.expect_text("Partner Blocked Co is credit blocked", within="dialog")
        o.dialog.click("Close", section="footer")
        o.expect_field("partner_id", equals="Blocked Co")
        o.expect_field("pricelist_id", equals="Lab USD VIP")
