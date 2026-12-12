"""Files and first message for the case agents of a coordinating session.

`common/` (once per session) holds the rules and the whole oqa.ui API; each case gets a `brief.md`. The agent receives the same
text in its first message (`bundle`), so it needs no file reads: every extra command re-reads the whole conversation.
"""
from .. import paths
from . import prompts
from .context import build_context, case_dir, session_dir
from .mailbox import launcher


def common_dir(sid):
    return session_dir(sid) / "common"


def _common_text():
    return "\n".join([
        "# Common to every case of this session", "",
        "Write the Python test script for ONE approved Odoo testcase. The script implements every approved step in order, with",
        "`with o.step(n, \"...\")` and the same numbers, and keeps the approved expectations. Never substitute a different field",
        "with a similar name; if a checked field is not on the form, verify it via developer mode (`o.expect_record_data`).", "",
        prompts.rules()])


def write_common(sid):
    """Written once per session; returns the folder."""
    folder = common_dir(sid)
    paths.write_text(folder / "common.md", _common_text())
    paths.write_text(folder / "api.md", prompts.api())
    return folder


def write_brief(sid, cid, rpc=None, context=None):
    """The case's own brief (steps, rules of this case, screens, knowledge): returns its path."""
    from .. import store
    context = context or build_context(sid, store.case(sid, cid), rpc)
    path = case_dir(sid, cid) / "brief.md"
    paths.write_text(path, f"Rules: {common_dir(sid) / 'common.md'}\nAPI: {common_dir(sid) / 'api.md'}\n\n{context}")
    return path


def bundle(context, session_text=""):
    """The first message body: approved case first, then the shared reference."""
    return "\n\n".join(filter(None, ("# Your case\n\n" + context, session_text, _common_text(), prompts.api())))


def timed_bundle(sid, case_text, context):
    """Keep the approved case and a usable API on the first message of a timed run."""
    return "\n\n".join((
        case_text,
        """First reply: a complete script using the actual actions, technical fields and step numbers above. The example shows syntax only:
```python
def test(o, data):
    with o.step(1, "Create a quotation"):
        o.open("sale.action_quotations")
        o.new()
        o.form.set(partner_id="Example Customer")
        o.form.lines.add("order_line", product_id="Example Product", product_uom_qty=2)
        o.expect_field("partner_id", equals="Example Customer")
    with o.step(2, "Update the quantity"):
        o.form.lines.set("order_line", row=0, product_uom_qty=3)
        o.expect_line("order_line", row=0, product_uom_qty=3)
```
Write `with o.step(...):` and indent each action and check beneath it. Pass existing many2one values as displayed text. Pass tags as a list of labels.
Use only the current approved title and ordered steps above, even if you just finished a similar case. Each step must check every listed field using the exact technical name.
For selections, use the actual option key or displayed label listed in the screen details below. Preserve the label spelling.
For line fields, use the column's technical name as a keyword, as in `product_uom_qty=3`. For a line's value use `o.expect_line`, not a parent form field check.
Other calls: o.form.clear_relation("partner_id"), o.form.save(), o.notebook.open(label="Other Info"),
o.click(name="action_confirm"), o.expect_status("state", "Confirmed"), o.expect_visible(field="origin"),
o.expect_absent(field="origin"), o.expect_column("discount", table="order_line", visible=False), and data.date(2).
For button visibility, use o.expect_visible(button="action_confirm") or o.expect_absent(button="action_confirm").
To prove whether a field is required, use o.expect_field_state("field", required=True) or required=False.
To check all dropdown choices after changing a controlling field, use o.expect_options("field", equals=["First", "Second"]).
For a paginated list use o.expect_page(first, last, total) and o.expect_count(count, current_page=True) for rendered rows.
To verify a specific cell on that page, use o.expect_list_row(row_label, name=row_label) with the approved column.
This reads the row on the current page so the script can continue from that page.
To remove an embedded row, prove its position with o.expect_line("order_line", row=1, quantity=2) and then use
o.form.lines.remove("order_line", row=1). Use the actual identifying column and value from the approved step. If a visible
cell label already uniquely identifies the row, you can pass that label instead. Keep the approved line fields and fixtures.
When a case creates a form and then checks dependents on that same form, use o.new() and keep it unsaved.
Save when a step explicitly requests it or the next action requires a persisted record, such as reopening it from the list.
When a step approves saving and the required setup is unspecified, check the required fields and use
o.form.fill_required(data) for remaining fields. Preserve deliberately empty fields and any setup values named by the testcase.
Use o.setup() for explicitly approved RPC only. Use data.create("module.model", key="fixture", name=label) for an approved create.
Use data.key("customer") with a descriptive label for every new fixture.
For a new record use a variable like `label = data.key("new contact")`, pass `name=label`, then search and verify the same
variable. The session ID, case ID and timestamp are not fixture values. Keep pre-existing choices by their approved visible names.
Never treat an invisible technical field as the approved control if a visible selection or other widget represents the same operation.
Never use raw selectors, fixed IDs or sleeps.
After a browser run, send a verdict only if the approved observations are proven. Format it as:
VERDICT PASS [RUN]: <what the UI proved>
CHECK 1 [S1.C1]: <observed result using the actual IDs>
If a UI check contradicts the approved expectation, use VERDICT FAIL [FAILED_STEP] and cite the failed check as S2.FAIL
with its actual step number. Keep the approved expected value in the script even when it fails.
For a script problem reply REPAIR: <observed cause> then the corrected Python block, or PROBE the specific screen or control.
""",
        f"Look up exact API calls with `{launcher()} session reference --session {sid} --find KEYWORD` "
        "(e.g. --find 'activity|calendar|download'); omit --find for the full reference. "
        "If the screen and the required fields are listed below, write the script from that metadata. "
        "If a necessary field is missing, reply PROBE {\"action\":\"screen\",\"xmlid\":\"module.action\"}.",
        context.removeprefix(case_text).lstrip(),
    ))
