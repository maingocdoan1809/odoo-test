from datetime import date

import pytest

from oqa.recipe.moments import resolve

TODAY = date(2026, 12, 23)                                              # a Wednesday


@pytest.mark.parametrize("text,expected", [
    ("{today}", "2026-12-23"), ("{today-36} 12:00", "2026-11-17 12:00"), ("{month+0:first} 00:00", "2026-12-01 00:00"), ("{month-1:last}", "2026-11-30"),
    ("{month+1:first}", "2027-01-01"), ("{month-12:10}", "2025-12-10"), ("{month-10:31}", "2026-02-28"), ("{month+0:days} ngày", "31 ngày"),
    ("{week+0:mon}~{week+0:sun}", "2026-12-21~2026-12-27"), ("{month+0:first|%Y/%m/%d}", "2026/12/01"), ("{run} {num} {n}", "{run} {num} {n}")])
def test_relative_dates(text, expected):
    assert resolve({"a": [text, 5]}, TODAY) == {"a": [expected, 5]}


@pytest.mark.parametrize("text", ["{month}", "{month+0:0}", "{week+0:abc}", "{today:first}", "{today + 1}"])
def test_a_date_that_means_nothing_is_an_error(text):
    with pytest.raises(ValueError):
        resolve(text, TODAY)
