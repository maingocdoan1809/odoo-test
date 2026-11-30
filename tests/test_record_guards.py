"""A recorded action that could never be saved in a script is refused when it is recorded, not later when the step is closed."""
import os
import sys

import pytest

sys.path.insert(0, os.path.dirname(__file__))
from odoofake import approve, fake, live  # noqa: E402,F401  (fixtures and helpers)
from oqa import live as livemod  # noqa: E402
from oqa.state import GateError  # noqa: E402

FILL = "await page.getByRole('searchbox').fill('abc');"
ENTER = "await page.getByRole('searchbox').press('Enter');"
OPTION = "await page.getByRole('option', { name: 'Search Name for: abc' }).click();"


def _after(monkeypatch, *recorded):
    """The events of attempt 1 of case T-1 with these actions already recorded."""
    log = [{"kind": "action_recorded", "case": "T-1", "attempt": 1, "code": code} for code in recorded]
    monkeypatch.setattr(livemod.events, "read", lambda directory: log)


class _Session:
    dir = None


def _misuse(code):
    return livemod._search_misuse(_Session(), "T-1", 1, code)


def test_fill_and_enter_in_one_fragment_is_misuse(monkeypatch):
    _after(monkeypatch)
    assert _misuse(FILL + "\n" + ENTER)
    assert _misuse(ENTER)


def test_enter_after_a_recorded_search_fill_is_misuse(monkeypatch):
    _after(monkeypatch, FILL)
    assert _misuse("await page.keyboard.press('Enter');")


def test_a_result_row_or_cell_right_after_the_fill_is_misuse(monkeypatch):
    _after(monkeypatch, FILL)
    assert _misuse("await page.getByRole('row', { name: 'abc' }).click();")
    assert _misuse("await page.getByRole('cell', { name: 'abc' }).click();")


def test_the_suggestion_click_and_other_actions_are_fine(monkeypatch):
    _after(monkeypatch, "await page.goto('http://x/web');")
    assert not _misuse(FILL)
    assert not _misuse(FILL + "\n" + OPTION)
    _after(monkeypatch, FILL)
    assert not _misuse(OPTION)
    assert not _misuse("await page.getByRole('button', { name: 'New' }).click();")


def test_enter_elsewhere_is_fine_when_no_search_was_typed(monkeypatch):
    _after(monkeypatch, "await page.getByRole('textbox', { name: 'Name' }).fill('abc');")
    assert not _misuse("await page.keyboard.press('Enter');")


def test_act_refuses_a_recorded_search_with_enter_before_running_anything(live):
    session, ws, store = live
    approve(session, ws, store)
    livemod.start(session, "T-1")
    with pytest.raises(GateError, match="oqa tool T-1 search"):
        livemod.act(session, "T-1", "run-code", [], FILL + "\n" + ENTER, record=True)


def test_a_name_after_a_json_line_break_is_not_taken_for_a_foreign_name(live):
    from oqa import record_names, workspace

    session, ws, store = live
    approve(session, ws, store)
    livemod.start(session, "T-1")
    prefix = workspace.load(session.ws)["test_prefix"]
    own = record_names.fixture_prefix(session, "T-1", prefix) + "x"
    content = f'Name,Sales Price\n{own},10\n,20\n'                 # the text of a script holds the line breaks as backslash-n
    assert record_names.foreign(session, "T-1", f"buffer: Buffer.from({content!r})", prefix) == []
    other = "AUTO_TEST_fixed_name"
    assert record_names.foreign(session, "T-1", f"Name\\n{other},10", prefix) == [other]
