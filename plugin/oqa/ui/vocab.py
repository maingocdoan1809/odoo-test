"""Words and selectors that differ between Odoo versions and languages, in one place.

Every `o.*` command that has to recognise a control by its wording or an icon reads it here instead of from its own constant. A workspace
overrides or extends any entry in its JSON (`"ui_vocab": {"save_labels": ["Speichern"], "favorite_delete": [".my-trash"]}`), so a new
environment is a data change, not a code change. `get(key)` returns a list (labels, selectors) or a regex string (words)."""
_DEFAULTS = {
    "save_labels": ["Save", "Save & Close", "Save & close", "Lưu", "保存", "保存して閉じる"],
    "add_line": [".o_field_x2many_list_row_add > a"],
    "search_input": [".o_searchview_input", ".o_searchview input"],
    "favorite_edit": [".fa-pencil", ".oi-pencil"],
    "favorite_delete": [".fa-trash-o", ".fa-trash", ".oi-trash"],
    "archive_words": r"archive|アーカイブ|lưu trữ",
    "default_words": r"default|デフォルト|mặc định",
}
_overrides = {}

from contextlib import contextmanager
from contextvars import ContextVar

_active = ContextVar("oqa_ui_vocab", default=_overrides)

def configure(overrides):
    """Set overrides in the current execution context."""
    _active.set(dict(overrides or {}))


@contextmanager
def using(overrides):
    token = _active.set(dict(overrides or {}))
    try:
        yield
    finally:
        _active.reset(token)


def get(key):
    base, extra = _DEFAULTS[key], _active.get().get(key)
    if extra is None:
        return base
    if isinstance(base, list):
        return [*([extra] if isinstance(extra, str) else extra), *[x for x in base if x not in extra]]
    return f"(?:{extra})|(?:{base})"


def selector(key):
    """The list entries of a selector key as one CSS selector list."""
    return ", ".join(get(key))
