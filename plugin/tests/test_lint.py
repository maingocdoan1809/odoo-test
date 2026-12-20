from oqa.run import lint


def test_database_action_id_is_rejected_as_a_positional_button_name():
    script = 'def test(o, data):\n    with o.step(1):\n        o.click("346")\n        o.expect_visible(view="form")\n'
    assert any("database-specific action id" in problem for problem in lint.check(script))

GOOD = '''
def test(o, data):
    with o.setup():
        data.create("res.partner", key="p", name=data.key("p"))
    with o.step(1, "Create ticket"):
        o.open("helpdesk.action_ticket")
        o.new()
        o.form.set(name=data.key("t"), partner_id=data.pick("res.partner"))
        o.form.save()
        no = o.form.value("number")
        o.expect_field("number", matches=r".+")
    with o.step(2, "Reopen"):
        o.list.search("name", data.key("t"), open_unique=True)
        o.expect_field("number", equals=no)
'''


def test_good_script_passes():
    assert lint.check(GOOD, setup_allowed={("res.partner", "create")}, under_test={("helpdesk.ticket", "create")}) == []


def test_rpc_write_inside_a_step_is_refused():
    bad = GOOD.replace('o.new()', 'data.create("helpdesk.ticket", name="x")')
    problems = lint.check(bad)
    assert any("outside `with o.setup():`" in p for p in problems)


def test_rpc_setup_on_what_the_case_checks_is_refused():
    bad = GOOD.replace('"res.partner", key="p"', '"helpdesk.ticket", key="p"')
    problems = lint.check(bad, under_test={("helpdesk.ticket", "create")})
    assert any("what the testcase checks" in p for p in problems)


def test_unapproved_setup_is_refused():
    assert any("not approved" in p for p in lint.check(GOOD, setup_allowed=set()))


def test_direct_rpc_client_access_is_refused():
    code = GOOD.replace("data.create(", "o.rpc.call(")
    assert any("direct RPC" in p for p in lint.check(code))


def test_numeric_substrings_cannot_prove_multiple_amounts_in_the_same_field():
    code = '''
def test(o, data):
    with o.step(1, "Totals"):
        o.expect_field("tax_totals", contains="200")
        o.expect_field("tax_totals", contains="20")
        o.expect_field("tax_totals", contains="220")
'''
    assert any("numeric contains checks" in p for p in lint.check(code))
    precise = code.replace('contains="20"', 'matches=r"\\b20\\b"')
    assert lint.check(precise) == []


def test_step_without_check_ids_sleeps_and_css_are_refused():
    bad = GOOD.replace('o.expect_field("number", equals=no)', 'o.page.locator(".x").click()\n        import time\n        time.sleep(2)')
    bad += '\n# /odoo/action-221\nX = "/odoo/action-221"\n'
    problems = " | ".join(lint.check(bad))
    assert "no o.expect_" in problems and "no fixed waits" in problems and "raw page" in problems and "database-specific id" in problems


def test_values_of_the_run_and_observed_values_are_refused():
    bad = GOOD.replace('equals=no', 'equals="TMR00008250"').replace('data.key("t"), open', '"AUTO_TEST_t_AL01_1203", open')
    problems = " | ".join(lint.check(bad, run_keys=["AUTO_TEST_t_AL01_1203"], observed=["TMR00008250"]))
    assert "value of this run" in problems and "repeats a value the app showed" in problems


def test_setup_after_steps_is_refused():
    bad = GOOD.replace("    with o.setup():\n        data.create(\"res.partner\", key=\"p\", name=data.key(\"p\"))\n", "") + \
        "\n    with o.setup():\n        data.create('res.partner', name='x')\n"
    bad = bad.replace("\n    with o.setup():\n        data.create('res.partner', name='x')\n", "\n    with o.setup():\n        data.create('res.partner', name='x')\n")
    assert any("before step 1" in p for p in lint.check(bad))
