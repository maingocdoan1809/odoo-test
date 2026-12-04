# oqa.ui API (the only calls a script may use)

```python
def test(o, data):
    with o.setup():                          # optional, before step 1: ONLY approved setup over RPC
        data.create("model.name", key="k", name=data.key("label"), partner_id=data.ref("other"))
        data.create_many("model.name", 81, lambda i: {"name": data.key(f"row{i}")})
    with o.step(1, "title"):                 # one block per approved step, numbers as approved
        ...
        o.expect_...(...)                    # at least one check per step, on the screen
```

Navigation: `o.open("module.action_xmlid")`, `o.open("module.action_xmlid", record=data.ref("k"))`, `o.menu("App / Menu / Item")` (only when the
testcase checks the menu path), `o.back()` (breadcrumb), `o.new()`.
Buttons: `o.click(name="action_confirm")` (technical name, preferred) or `o.click(label="Confirm")`; for a button whose `name` is an action number, pass the action XML ID the sitemap shows
(`o.click(name="sale.action_view_sale_advance_payment_inv")`); a numeric-only button name is refused by the lint. `confirm=True|False` answers the dialog that follows;
`o.action_menu("Archive", confirm=True)` (gear menu; answers the confirmation dialog if one appears). Leave out `confirm` when the test needs to inspect the dialog. Use `o.list.switch("list")` when the testcase requires a specific view type; basic search and row checks also work on kanban.
When a button is not visible, its error includes the live condition and visible alternatives. `o.observe()` reads the currently open browser page and accessibility tree. `o.explore_click(label="More")` clicks one exact visible control and returns the updated page observation; use it to inspect menus and tabs instead of guessing selectors.
Notebook tabs also accept `o.click(name="technical_tab_name")` or `o.click(label="Visible Tab Label")` when unique.
Use `o.notebook.tabs()` to list visible notebooks and their active tabs, and `o.notebook.open(name="technical_tab_name")` or `o.notebook.open(label="Visible Tab Label", notebook=...)` to activate a specific tab.
For duplicate tab labels use a notebook's technical name or a unique technical tab name in that notebook. If neither is available, use the current one-based visible notebook index from `o.notebook.tabs()`. PROBE also supports `tabs` and `tab` with the same selector.
`o.action_menu("Duplicate")` registers the new copy as a fixture when Odoo confirms it was just created by the current profile.
Form: `o.form.set(field=value, ...)` in dependency order (a field that controls others first); many2one/many2many take the display text;
selection takes the label; date takes `data.date(days)`; `o.form.first_choice("field")` picks the first option the form offers (use it when the testcase accepts any valid value: it respects the field's domain, unlike data.pick); `o.form.fill_required(data)` fills remaining required fields; `o.form.save()`;
If a relation offers no options, check the form domain and fill the controlling fields required by the testcase before retrying. A read-only lookup with no accessible records may indicate missing fixture data. An empty dropdown while preparing a form is a recoverable tool outcome, unless the approved testcase specifically checks for that empty choice.
`msg = o.form.save(expect_error=True)` when the save must be refused; `o.form.discard()`; `x = o.form.value("field")`; `o.form.upload("field", path)`;
`o.form.record_id()`.
Tables and embedded x2many views: `o.form.lines.add("order_line", product_template_id=product, product_uom_qty=2)` adds a list row by technical field name. The same method supports an embedded kanban when its visible Add/New control opens a card form (a many2many kanban first opens a select dialog: the tool presses its New button and fills the form); `o.form.lines.cards("child_ids")` reads visible card text (the Add card and spacing ghosts are excluded) and `o.form.lines.count(...)` counts either rendered rows or cards. Sitemap context names whether each x2many is list, form, or kanban. For an unfamiliar kanban editor, observe the live page and use its visible Add control; do not assume it is a list. Cards are not editable in place: `o.form.lines.set` and `o.form.lines.remove` refuse them; open the card on screen instead. Invoice lines use `invoice_line_ids`: to apply exactly one tax, pass `replace_tags={"tax_ids": [tax]}` to `lines.add` alongside the product, quantity and price. `o.form.lines.rows("order_line")` returns list cells; `o.expect_field("order_line", contains=product)` checks rendered row/card text. Never guess selectors or click "Add a line" by label.
Edit an existing inline row with `o.form.lines.set("order_line", price_unit=120)`. Pass a zero-based `row` when multiple rows are visible. `replace_tags` is also available when editing. Open an embedded row or card by distinctive visible text with `o.form.lines.open("child_ids", email)` and check its form in the dialog or screen that opens. For a Kanban card dialog, use `o.form.lines.edit_card("child_ids", old_email, email=new_email)` to save changes or add `discard=True` to cancel them. Use `o.form.lines.link("related_ids", unique_text, search_label="Name")` to choose an existing record from the many2many Select dialog.
For a many2many attachment widget, use `o.form.attachment_names("attachment_ids")`, `o.form.remove_attachment("attachment_ids", filename)`, and `o.expect_attachments("attachment_ids", names=[filename])`. Compare the exact visible file names. `o.form.upload("attachment_ids", [file1, file2])` uploads multiple files when the widget permits it. For a many2many checkbox widget, `o.form.check_options("categories", "First Choice", "Second Choice", checked=False)` clears the specified choices.
List: `o.list.search("field", value, open_unique=True)`; `o.list.filter("Ready filter label")`; `o.list.group("Group label")`; `o.list.clear()`;
`o.list.open_row(text)`; `o.list.rows()`; `o.list.select_row(text)`; `o.list.select_all()`. `o.list.import_file(path)` opens Odoo's import screen and uploads a file for preview; `o.list.import_apply(test=True)` clicks Test, `o.list.import_apply()` clicks Import/Resume. Use Test when the case calls for validation without importing.
Use `selected=False` to clear a row or page selection. `o.list.page("next")` and `o.list.page("previous")` use the active screen's main pager. `o.list.page_range(exact=True)` reads (first, last, total) and resolves a lazy total shown with a plus sign. Verify the result with `o.expect_page(first, last, total)`. For a grouped list use `o.expect_groups({"Japan": 41})` to check a header count and `o.list.expand_group("Japan", expanded=True)` to open it.
For a wizard or confirmation dialog, use `o.dialog.text()`, `o.dialog.click("Continue")`, or `o.dialog.confirm(accepted=False)`. These operate inside the active dialog. If two buttons share a label, specify the tested section: `o.dialog.click("Close", section="footer")` or `o.control.click("Close", scope="dialog_footer")`. Verify its content with `o.expect_text(text, within="dialog")`.
For a custom action opened by a screen button, pass `label=` to `o.list.search` when the visible search suggestion uses a different label.
Checks (all read the screen, each takes the evidence picture): `o.expect_field("field", equals=|contains=|matches=|empty=)`,
`o.expect_notification("text")` (right after the action: Odoo hides it after 2-3 s), `o.expect_text("text", within="dialog")`,
`o.expect_count(n)` (pager total), `o.expect_rows(contains=[...], absent=[...])`, `o.expect_absent(button=|field=|text=)`,
`o.expect_visible(button=|field=|view=)`, `o.pgadmin.check("SELECT ... WHERE name = '%s'" % data.key("x"), expect=[{"col": "value"}])`.
When the expected result is opening a screen, use `o.expect_visible(view="records")` for a list or kanban, or specify the type the screen must show from `list`, `kanban`, `calendar`, `graph`, `pivot`, `activity`, and `form`. `o.expect_form(new=True)` checks a new record form. Use `view="import_screen"` after `o.list.open_import()` and `view="import"` after upload to check the preview.
`o.expect_line("table_field", row=0, quantity=2, price_unit=100)` checks named columns in one visible inline row. Supply the zero-based `row` index whenever the table has multiple visible rows.
Data: `data.key("label")` unique per run; `data.pick("model", domain)` display text of an existing record (read only);
`data.count("model", domain)`; `data.ref("k")` id of a setup record; `data.date(days)`; `data.parse_date(text, with_time=False)` for a date read on screen; `data.format_date(d, with_time=False)` for a date comparison in the profile's format; `data.file("name.csv", code=data.key("c"))`.
For cases that allow synthetic source files, generate them before the first step. `data.file("qa_customers.csv", text="Name,Email\n...")` creates a named CSV even when no attachment exists; `data.file("qa_customers.xlsx", text="Name,Email\n...")` (or `rows=[["Name","Email"],["Ada","ada@example.invalid"]]`) creates a workbook; `data.file("fixture.docx", text=data.key("revision-a"))` prepares a DOCX. Each call gives a separate file. A missing required attachment raises NEEDS_SETUP with the filename; repair by generating a compatible fixture from the approved testcase, never by silently skipping the import.
Use the path returned by `data.file` when uploading or importing. `data.date(days)` returns a date. For a specific local hour and minute use `datetime.datetime.combine(data.date(days), datetime.time(hour, minute))`.
RPC preparation: `data.pick("model", domain, field="id")` can supply an ID at runtime. Inside approved `o.setup()`, `data.call("model", "method", data.ref("k"))` executes the model and method listed in the plan.
For a many2one field selected by `data.pick`, use `relation_id=True` when setup needs the linked record ID. The default returns its display text.
When Odoo itself generates child records for a fresh fixture during setup, call
`data.generated("parent.model", "parent_key", "child_ids")` in setup after the generating operation.
Use an actual one2many field of the saved parent. This authorizes editing those new children through the UI.
Use `data.pick` with a domain scoped to `data.ref("parent_key")` to find the children for navigation.

When a field is hidden or read-only, the error says which condition hides it: set the controlling field first.

Rules (checked by code, a script breaking one is refused):
- No CSS, no `o.page`, no sleeps, no imports except `re` and `datetime`.
- No record ids, no `action-123`, no fixed `AUTO_TEST_...` names: use xmlids, `data.key`, `data.ref`.
- Never put a value the app produced (a sequence number, a date it computed) as a literal: read it in the step that creates it
  (`no = o.form.value("name")`) and compare later steps with that variable.
- Expected values come from the approved steps (testcase or BD), from data.key/data.pick, or from values read earlier.
- A field or relation that identifies which on-screen row satisfies an expected result is itself part of the check. Match it using visible UI evidence. Report BLOCKED when the profile cannot show it. RPC may supply fixture inputs and a record to navigate to, including its ID.
- Use `o.expect_line("order_line", product_uom_qty=2, price_unit=100)` to verify named columns of a single visible row. Pass `row=0` for the first row when order matters. For amounts within a multi-value field, match the amount or its label and complete number; `contains="20"` also matches 200 or 220.
- data.create/write/call only inside `o.setup()` and only for the approved setup; what the testcase checks is done on the screen.
- Treat existing records as read-only references. Any record the test changes in setup or on screen must be created for this run.

## Primitive UI operations
Use these to compose a replayable path when an Odoo-specific helper cannot reach a visible control:
- `o.control.click(label, scope="active", role="button")` clicks an exact visible label, title, or aria-label. Choose scope `form`, `dialog`, or `toolbar` for a known region, and role `button`, `link`, `tab`, or `menuitem`.
- `o.control.options(field)` reads the actual choices of an editable field. Use `o.control.choose(field, label)` to choose a specific displayed option, or `o.form.first_choice(field)` when the approved testcase permits any valid choice.
- `o.control.fill(field, value)` edits one text input. `o.control.press(field, "Tab")` leaves it to trigger validation or onchange. Also supported: Escape, ArrowUp, ArrowDown, Enter.
- Use `o.list.page("next")` or `o.list.page("previous")` and `o.expect_page(first, last, total)` for pagination. Reopen the action before applying a corrected search if the current view may have changed.
- For a requirement about a particular row position, check the identifying column with `o.expect_line(field, row=..., ...)` immediately before opening that same record with `o.form.lines.open(field, value, row=...)`. Row indices are zero-based.
