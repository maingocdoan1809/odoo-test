from types import SimpleNamespace

import pytest

from oqa.ui.errors import ToolError
from oqa.ui.listview import ListView


def _list(offered):
    clicked = []

    class Item:
        def __init__(self, text):
            self.text = text

        def inner_text(self):
            return self.text

        def click(self):
            clicked.append(self.text)

    box = SimpleNamespace(fill=lambda value: None)
    root = SimpleNamespace(locator=lambda sel: SimpleNamespace(first=box))
    o = SimpleNamespace(page=object(), visible=lambda sel, scope: [Item(t) for t in offered], shot=lambda *a: None,
                        settle=lambda: None, diagnose=lambda: {})
    return ListView(o), root, clicked


OFFERED = ["Search Product for: x", "Search Product for: x", "Search Product Category for: x"]


def test_record_name_search_takes_odoos_default_suggestion_when_the_view_names_the_field_differently():
    view, root, clicked = _list(OFFERED)
    view._search(root, "Name", "x", by_default=True)
    assert clicked == ["Search Product for: x"]


def test_other_fields_still_need_their_own_suggestion():
    view, root, _ = _list(OFFERED)
    with pytest.raises(ToolError, match="offers no 'Name' suggestion"):
        view._search(root, "Name", "x")
