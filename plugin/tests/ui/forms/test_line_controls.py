"""`oqa browser controls`: what an embedded list offers, read from a DOM shaped like Odoo 17's x2many widget."""
from oqa.browser.dispatch import Dispatcher
from tests.ui.forms.test_form_browser import odoo, page  # noqa: F401  (page is a fixture)

HTML = """<body><div class="o_form_view">
 <div class="o_field_widget o_field_many2many o_field_x2many o_field_x2many_list" name="related_change_ids">
  <div class="o_list_renderer"><table class="o_list_table">
   <thead><tr><th data-name="request_number">Request No</th><th data-name="subject">Subject</th></tr></thead>
   <tbody><tr class="o_data_row"><td class="o_data_cell" name="request_number">CHR1</td><td class="o_data_cell">Move</td>
     <td><button name="delete" class="fa fa-trash-o" aria-label="Delete row">Delete row</button></td></tr>
    <tr class="o_field_x2many_list_row_add"><td><a href="#" role="button">Add a line</a><button name="action_create_new" type="button">Add new</button></td></tr>
   </tbody></table></div></div>
 <div class="o_field_widget o_field_many2many o_field_x2many" name="knowledge_ids">
  <div class="o_list_renderer"><table><thead><tr><th data-name="title">Title</th></tr></thead>
   <tbody><tr class="o_field_x2many_list_row_add"><td><a href="#" role="button">Add a line</a></td></tr></tbody></table></div></div>
</div></body>"""


def test_controls_of_one_table_with_the_operation_that_fits_each(page, tmp_path):  # noqa: F811
    page.set_content(HTML)
    o = odoo(page, tmp_path, {})
    found = Dispatcher(o)._controls("related_change_ids")
    assert (found["kind"], found["rows"], found["readonly"]) == ("list", 1, False)
    assert [c["name"] for c in found["columns"]] == ["request_number", "subject"]
    by_label = {c["label"]: c for c in found["controls"]}
    assert not any(c.get("name") == "related_change_ids" for c in found["controls"])   # the widget itself is not a control
    assert "line.add" in by_label["Add a line"]["hint"] and "related_change_ids" in by_label["Add a line"]["hint"]
    assert "ref" in by_label["Add new"]["hint"] and by_label["Add new"]["name"] == "action_create_new"
    assert "line.remove" in by_label["Delete row"]["hint"]


def test_controls_only_list_the_asked_table(page, tmp_path):  # noqa: F811
    page.set_content(HTML)
    found = Dispatcher(odoo(page, tmp_path, {}))._controls("knowledge_ids")
    assert [c["label"] for c in found["controls"] if "Add" in c.get("label", "")] == ["Add a line"]
