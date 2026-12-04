"""Browser expressions shared by the Odoo UI tools."""
from pathlib import Path

# Records of the screen's own list/kanban, never the rows or cards of an x2many embedded in a form.
RECORDS = (".o_list_view:not(.o_field_x2many) .o_data_row, "
           ".o_kanban_view:not(.o_field_x2many) .o_kanban_record:not(.o_kanban_ghost):not(.o-kanban-button-new)")
SCREEN = Path(__file__).with_name("screen.js").read_text(encoding="utf-8").strip()
PENDING_HOOK = f"{SCREEN}.pending()"
QUIET = f"{SCREEN}.quiet"
SNAPSHOT = f"{SCREEN}.snapshot"
HIGHLIGHT = f"{SCREEN}.highlight"
UNHIGHLIGHT = f"{SCREEN}.unhighlight"
FORM_VALUES = f"{SCREEN}.formValues"
CELL_VALUE = f"{SCREEN}.cellValue"
ROW_CELLS = f"rows => rows.map(row => [...row.cells].filter(cell => cell.getClientRects().length).map({CELL_VALUE}))"
