def test(o, data):
    with o.step(1, "Open Service Orders"):
        o.open("oqa_logic_lab.action_service_orders")
        o.expect_visible(view="records")
    with o.step(2, "Start a new service order"):
        o.new()
        o.expect_field("kind", equals="Service")
        o.expect_field("discount_pct", equals=10)
