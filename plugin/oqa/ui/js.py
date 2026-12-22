"""Browser expressions shared by the Odoo UI tools."""
from pathlib import Path

MODAL = ".modal:not(.o_inactive_modal) .modal-content"
LIST_ROWS = ".o_data_row"
KANBAN_CARDS = ".o_kanban_record:not(.o-kanban-button-new):not(.o_kanban_ghost)"
TOP_LEVEL = ":not(.o_form_view *, .o_field_x2many, .o_field_x2many *)"
RECORD_VIEWS = f":is(.o_list_view, .o_kanban_view){TOP_LEVEL}"
LIST_RECORDS = f".o_list_view{TOP_LEVEL} {LIST_ROWS}{TOP_LEVEL}"
RECORDS = f"{LIST_RECORDS}, .o_kanban_view{TOP_LEVEL} {KANBAN_CARDS}{TOP_LEVEL}"
IMPORT_READY = ".o_import_action, button.o_import_file"
IMPORT_PREVIEW = ".o_import_data_content"
CALENDAR_POPOVER = ".o_popover:has(.o_cw_body), .modal:has(.o_cw_popover_fields_secondary)"
ACTIONS_TOGGLE = (".o_cp_action_menus button:has(.fa-cog, .oi-cog), "
                  ".o_cp_action_menus:not(:has(button .fa-cog, button .oi-cog)) button.dropdown-toggle")
_FORM_OPTION_ROWS = (".o-autocomplete--dropdown-menu .o-autocomplete--dropdown-item, .ui-autocomplete li, "
                     ".o-autocomplete .dropdown-menu li, .o_select_menu_menu .o_select_menu_item, "
                     ".o-dropdown--menu .o_select_menu_item")
FORM_OPTIONS = (f"{_FORM_OPTION_ROWS}, "
                f":is(.o-overlay-container .o_popover [role=menuitem], .o-overlay-container [role=option])"
                f":not(:is({_FORM_OPTION_ROWS}) *)")
SCREEN = Path(__file__).with_name("screen.js").read_text(encoding="utf-8").strip()
PENDING_HOOK = f"{SCREEN}.pending()"
QUIET = f"{SCREEN}.quiet"
SNAPSHOT = f"{SCREEN}.snapshot"
HIGHLIGHT = f"{SCREEN}.highlight"
UNHIGHLIGHT = f"{SCREEN}.unhighlight"
FORM_VALUES = f"{SCREEN}.formValues"
CELL_VALUE = f"{SCREEN}.cellValue"
ROW_CELLS = f"rows => rows.map(row => [...row.cells].filter(cell => cell.getClientRects().length).map({CELL_VALUE}))"
