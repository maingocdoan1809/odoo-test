from oqa.run import lint


def _problems(body):
    return lint.check("def test(o, data):\n    with o.step(1, 'x'):\n" + "".join(f"        {l}\n" for l in body) + "        o.expect_field('name', equals='x')\n")


def test_invented_method_names_the_closest_real_ones():
    out = _problems(["o.list.open('a')"])
    assert any("o.list has no `open`" in p and "open_row" in p for p in out)


def test_unknown_keyword_and_missing_argument_are_reported_with_the_signature():
    out = _problems(["o.expect_visible(label='Create')", "o.form.lines.remove(row=1)"])
    assert any("unexpected keyword argument 'label'" in p and "Signature:" in p for p in out)
    assert any("missing a required argument: 'field'" in p and "Signature:" in p for p in out)


def test_lines_remove_accepts_row_index_or_visible_text():
    assert not _problems(["o.form.lines.remove('invoice_line_ids', row=1)",
                          "o.form.lines.remove('invoice_line_ids', 'Consulting')"])


def test_real_calls_and_star_arguments_pass():
    assert not [p for p in _problems(["o.form.set(name='x')", "o.list.search('name', 'x', open_unique=True)",
                                       "o.form.set(**{'a': 1})", "o.control.breadcrumbs()"]) if "has no" in p or "got an unexpected" in p]
