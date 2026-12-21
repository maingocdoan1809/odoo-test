from unittest.mock import MagicMock, call

import pytest

from oqa.ui.errors import ExpectFailed, ToolError
from oqa.ui.listview import ListView
from oqa.ui.search_rules import MENU_ITEMS, SUBOPTIONS
from oqa.ui.view_checks import ViewChecks


@pytest.mark.parametrize("second", ["Example Beta", "Example Beta Extra"])
def test_related_suggestions_check_exact_labels_without_selecting_a_facet(second):
    checks = ViewChecks()
    checks.list = MagicMock()
    checks.page = MagicMock()
    checks._check = MagicMock()
    checks.shot = MagicMock()
    group, first, other = MagicMock(), MagicMock(), MagicMock()
    checks.list._expand_related_search.return_value = group, "Customer"
    first.inner_text.return_value = "Example Alpha"
    other.inner_text.return_value = second
    visible = group.and_.return_value
    visible.all.return_value = [first, other]

    if second == "Example Beta":
        assert checks.expect_search_suggestions("partner_id", "Example", includes=["Example Alpha", "Example Beta"]) == [
            "Example Alpha", "Example Beta"]
        assert checks._check.call_args.args[2] == [first, other]
    else:
        with pytest.raises(ExpectFailed):
            checks.expect_search_suggestions("partner_id", "Example", includes=["Example Alpha", "Example Beta"])
        assert checks.shot.call_args.kwargs == {"ok": False}
    visible.first.wait_for.assert_called_once_with(state="visible", timeout=3000)
    checks.list.search_related.assert_not_called()


def test_date_filter_selects_an_option_only_inside_its_own_accordion():
    o, section, parent, december = (MagicMock() for _ in range(4))
    view = ListView(o)
    view._search_section = MagicMock()
    view._search_section.return_value.__enter__.return_value = section
    o.visible.side_effect = [[parent], [december]]
    parent.inner_text.return_value = "Order Date"
    parent.get_attribute.return_value = "false"
    december.inner_text.return_value = "December"
    december.get_attribute.return_value = "false"

    view.filter("Order Date", option="December", enabled=True)

    assert o.visible.call_args_list == [
        call(MENU_ITEMS, section, timeout=0),
        call(SUBOPTIONS, parent.locator("xpath=.."), timeout=1),
    ]
    assert o._click_target.call_args_list == [call(parent), call(december)]


def test_remove_facet_rejects_a_value_shared_by_multiple_facets():
    o = MagicMock()
    o.diagnose.return_value = {}
    view = ListView(o)
    view._facet_items = MagicMock(return_value=[MagicMock(), MagicMock()])

    with pytest.raises(ToolError, match="Found 2 search facets"):
        view.remove_facet("Duplicate")

    o._click_target.assert_not_called()
