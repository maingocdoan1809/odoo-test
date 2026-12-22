"""Operations added so the AI and recipes can sort, page, group, keep favorites, press keys and read tooltips."""
from unittest.mock import MagicMock

import pytest

from oqa.browser.dispatch import command_name
from oqa.recipe import calls, ops
from oqa.ui.errors import ExpectFailed, ToolError
from oqa.ui.pointer import Pointer

GOOD = [("sort", {"field": "name", "direction": "descending"}), ("pager", {"first": 1, "last": 2}), ("group_by", {"field": "category"}),
        ("filter.fields", {}), ("favorite", {"label": "Mine"}), ("favorite.save", {"label": "Mine", "default": True, "shared": False}),
        ("favorite.delete", {"label": "Mine"}), ("press", {"key": "Shift+Tab", "times": 3}),
        ("expect.tooltip", {"text": "abc", "contains": "abcdef"}), ("export.fields", {}), ("export.add_all", {}), ("window", {"number": 2}), ("account", {"profile": "english"})]


@pytest.mark.parametrize("name, args", GOOD)
def test_recipe_and_browser_accept_the_same_arguments(name, args):
    ops.check_args(name, args)
    path, positional, keyword = calls.call_for(name, args)
    assert path.startswith("o.") and len(positional) + len(keyword) == len(args)


@pytest.mark.parametrize("name, args", [("press", {"key": "F5"}), ("sort", {"field": "name", "direction": "up"}),
                                        ("pager", {"first": 0}), ("press", {"key": "Tab", "times": "2"})])
def test_values_outside_the_closed_sets_are_refused(name, args):
    for check in (ops.check_args, calls.call_for):
        with pytest.raises(ValueError):
            check(name, args)


def page_with_tooltip(words):
    o = Pointer()
    o.scope, o.visible, o._check, o.page, o.diagnose = MagicMock(), MagicMock(), MagicMock(), MagicMock(), MagicMock(return_value={})
    o.scope.return_value.get_by_text.return_value.count.return_value = 1
    tip = MagicMock()
    tip.inner_text.return_value = words
    o.visible.return_value = [tip]
    return o, tip


def test_tooltip_check_hovers_and_records_the_expected_text():
    o, tip = page_with_tooltip("AUTO_TEST full name")
    o.expect_tooltip("AUTO_TEST", "full name")
    o.scope.return_value.get_by_text.return_value.nth.return_value.hover.assert_called_once_with(timeout=3000)
    o._check.assert_called_once_with("tooltip", "tooltip of 'AUTO_TEST' shows the expected text", [tip], expected="full name")


def test_tooltip_with_other_words_fails_with_what_it_says(monkeypatch):
    monkeypatch.setattr("oqa.ui.pointer.FIND_S", 0.01)
    o, _ = page_with_tooltip("something else")
    with pytest.raises(ExpectFailed) as failure:
        o.expect_tooltip("AUTO_TEST", "full name")
    assert failure.value.actual == "something else"


@pytest.mark.parametrize("name, args", GOOD)
def test_a_dotted_operation_reaches_the_browser_under_its_own_name(name, args):
    verb, _, leaf = name.partition(".")
    assert command_name(verb, {**args, "op": leaf} if leaf else args) == name


def test_a_new_tab_opens_on_the_current_screen_and_home_closes_it():
    from oqa.ui.identity import Identity
    o, first = Identity(), MagicMock()
    o.page, o.settle, o._sync_model = first, MagicMock(), MagicMock()
    second = first.context.new_page.return_value
    assert o.window(2) == 2 and o.page is second
    second.goto.assert_called_once_with(first.url, wait_until="domcontentloaded", timeout=45000)
    o.home_identity()
    assert o.page is first
    second.close.assert_called_once_with()
    with pytest.raises(ToolError, match="Tab 3 does not exist"):
        o.window(3)


def test_another_account_is_entered_and_left(monkeypatch):
    from oqa.ui.identity import Identity
    o, context = Identity(), MagicMock()
    o.profile, o.page = "admin", MagicMock()

    def enter():
        o.profile = "english"

    def leave(*_):
        o.profile = "admin"

    context.__enter__.side_effect, context.__exit__.side_effect = enter, leave
    monkeypatch.setattr("oqa.ui.identity.as_profile", lambda odoo, profile: context)
    assert o.account("english") == "english" and o.account("english") == "english"
    context.__enter__.assert_called_once_with()
    o.account("admin")
    assert o.profile == "admin"
    context.__exit__.assert_called_once_with(None, None, None)
