from oqa.run import script_units

SCRIPT = '''def test(o, data):
    with o.setup():
        data.create("res.partner", key="p", name=data.key("p"))
    with o.step(1, "Open"):
        o.open("base.action_partner_form")
        o.expect_visible(view="list")
    with o.step(2, "Create"):
        o.new()
        o.form.set(name=data.key("n"))
        o.expect_field("name", equals=data.key("n"))
    with o.step(3, "Back"):
        o.back()
        o.expect_visible(view="list")
'''


def test_one_step_answer_replaces_only_that_step():
    answer = 'STEP 2\n\n```python\nwith o.step(2, "Create"):\n    o.new()\n    o.form.set(name=data.key("n"), email="a@b.c")\n    o.expect_field("name", equals=data.key("n"))\n```'
    out = script_units.splice_step(SCRIPT, answer)
    assert 'email="a@b.c"' in out and out.count("with o.step(") == 3
    assert '    with o.step(2, "Create"):\n        o.new()\n        o.form.set(name=data.key("n"), email' in out
    assert 'data.create("res.partner"' in out and 'o.back()' in out and 'with o.step(1, "Open")' in out
    compile(out, "<s>", "exec")


def test_other_answers_are_left_alone():
    full = '```python\ndef test(o, data):\n    pass\n```'
    assert script_units.splice_step(SCRIPT, full) is None
    assert script_units.splice_step(SCRIPT, 'STEP 9\n```python\nwith o.step(9, "x"):\n    pass\n```') is None     # no such step
    assert script_units.splice_step(SCRIPT, 'STEP 2\n```python\nwith o.step(3, "x"):\n    pass\n```') is None     # number mismatch
