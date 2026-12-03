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
Buttons: `o.click(name="action_confirm")` (technical name, preferred) or `o.click(label="Confirm")`; `confirm=True|False` answers the dialog that follows;
`o.action_menu("Archive")` (gear menu).
Form: `o.form.set(field=value, ...)` in dependency order (a field that controls others first); many2one/many2many take the display text;
selection takes the label; date takes `data.date(days)`; `o.form.first_choice("field")` picks the first option the form offers (use it when the testcase accepts any valid value: it respects the field's domain, unlike data.pick); `o.form.fill_required(data)` fills remaining required fields; `o.form.save()`;
`msg = o.form.save(expect_error=True)` when the save must be refused; `o.form.discard()`; `x = o.form.value("field")`; `o.form.upload("field", path)`;
`o.form.record_id()`.
List: `o.list.search("field", value, open_unique=True)`; `o.list.filter("Ready filter label")`; `o.list.group("Group label")`; `o.list.clear()`;
`o.list.open_row(text)`; `o.list.rows()`; `o.list.select_row(text)`; `o.list.select_all()`.
Checks (all read the screen, each takes the evidence picture): `o.expect_field("field", equals=|contains=|matches=|empty=)`,
`o.expect_notification("text")` (right after the action: Odoo hides it after 2-3 s), `o.expect_text("text", within="dialog")`,
`o.expect_count(n)` (pager total), `o.expect_rows(contains=[...], absent=[...])`, `o.expect_absent(button=|field=|text=)`,
`o.expect_visible(button=|field=)`, `o.pgadmin.check("SELECT ... WHERE name = '%s'" % data.key("x"), expect=[{"col": "value"}])`.
Data: `data.key("label")` unique per run; `data.pick("model", domain)` display text of an existing record (read only);
`data.count("model", domain)`; `data.ref("k")` id of a setup record; `data.date(days)`; `data.format_date(d, with_time=False)` (the user's date format, for checks: never strftime with a fixed format); `data.file("name.csv", code=data.key("c"))`.

When a field is hidden or read-only, the error says which condition hides it: set the controlling field first.

Rules (checked by code, a script breaking one is refused):
- No CSS, no `o.page`, no sleeps, no imports except `re` and `datetime`.
- No record ids, no `action-123`, no fixed `AUTO_TEST_...` names: use xmlids, `data.key`, `data.ref`.
- Never put a value the app produced (a sequence number, a date it computed) as a literal: read it in the step that creates it
  (`no = o.form.value("name")`) and compare later steps with that variable.
- Expected values come from the approved steps (testcase or BD), from data.key/data.pick, or from values read earlier.
- data.create/write/call only inside `o.setup()` and only for the approved setup; what the testcase checks is done on the screen.
