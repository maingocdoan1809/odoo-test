def test(o, data):
    with o.step(1, "Open Orders"):
        o.open("oqa_logic_lab.action_orders")
        o.expect_visible(view="records")
    with o.step(2, "Check Manager Note is hidden and Internal Cost shown for this profile"):
        o.new()
        o.expect_absent(field="manager_note")
        o.expect_visible(field="internal_cost")
