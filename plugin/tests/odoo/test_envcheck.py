from oqa.run import envcheck


def test_hidden_and_group_gated_fields_named_in_the_text_are_reported():
    model_fields = {"attribute_line_ids": {"string": "Product Attributes"}, "discount": {"string": "Discount (%)"},
                    "name": {"string": "Name"}, "note": {"string": "Terms and conditions"}}
    form = {"attribute_line_ids": {"invisible": "1"}, "name": {"invisible": False}, "note": {"invisible": False}}
    gaps = {"discount": {"kind": "env", "message": "sale.order.line.discount needs the Discounts setting"}}
    text = "add a product attributes line, set discount (%) to 10 and write terms and conditions for the name"
    found = dict(envcheck.issues(text, "sale.order", form, model_fields, lambda n: gaps.get(n)))
    assert set(found) == {"attribute_line_ids", "discount"} and "Discounts" in found["discount"]


def test_one_word_label_on_a_plain_hidden_field_is_not_reported_but_a_table_is():
    fields = {"origin_payment_id": {"string": "Payment", "type": "many2one"}, "line_ids": {"string": "Lines", "type": "one2many"}}
    form = {"origin_payment_id": {"invisible": "1"}, "line_ids": {"invisible": "1"}}
    assert [n for n, _ in envcheck.issues("the payment lines", "m", form, fields, lambda n: None)] == ["line_ids"]


def test_short_labels_and_unnamed_fields_are_ignored():
    found = envcheck.issues("pick a name and a date", "m", {}, {"name": {"string": "Name"}, "x": {"string": "Other field"}},
                            lambda n: {"kind": "env", "message": "m"})
    assert found == []
