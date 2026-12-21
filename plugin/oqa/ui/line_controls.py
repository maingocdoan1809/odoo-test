"""What an embedded x2many list offers: its columns, rows and every control (Add a line, Add new, Delete row, ...)."""

TABLE_JS = """w => ({
  kind: w.querySelector('.o_kanban_view') ? 'kanban' : (w.querySelector('.o_list_view, .o_list_renderer') ? 'list' : 'other'),
  readonly: w.classList.contains('o_readonly_modifier'),
  rows: w.querySelectorAll('.o_data_row').length,
  optional_columns: !!w.querySelector('.o_optional_columns_dropdown'),
  columns: [...w.querySelectorAll('th[data-name]')].filter(e => e.offsetWidth || e.offsetHeight)
    .map(e => ({name: e.dataset.name, label: (e.innerText || '').trim()})),
})"""

HINTS = (
    ("Add a line", "line.add {field}: opens an inline row, a record form, or (many2many) a selector; then set cells or dialog.choose / dialog.choose_many"),
    ("Add new", "click with the ref shown (the name action_create_new is shared by several tables on the form): opens a creation dialog"),
    ("Delete row", "line.remove {field, row}"),
)


def hint(control, field):
    label = control.get("label") or ""
    for text, advice in HINTS:
        if text.lower() in label.lower():
            return advice.replace("{field}", f'"{field}"')
    if control.get("role") == "tr":
        return "row: line.set {field, row, values}, or row.open to open it"
    return ""


def table_info(widget):
    """Kind, row count, optional-columns toggle and the visible columns of the x2many widget."""
    return widget.evaluate(TABLE_JS)
