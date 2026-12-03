from oqa.run import case

SRC = '''
def test(o, data):
    name = data.key("x")
    with o.setup():
        data.create("m", key="k")
    with o.step(1, "a"):
        o.open("m.a")
    no = o.form.value("no")
    with o.step(2, "b"):
        o.expect_field("no", equals=no)
'''


def test_units_split_prelude_steps_and_in_between_statements():
    parts = case.units(SRC)
    assert [n for n, _ in parts] == [None, 1, 2]
    assert len(parts[0][1]) == 2 and case._is_setup(parts[0][1][1])
    assert len(parts[2][1]) == 2                                   # `no = ...` belongs to step 2
