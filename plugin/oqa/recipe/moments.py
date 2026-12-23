"""Dates written relative to the day of the run: {today}, {today-1}, {month+0:first}, {month-1:last}, {month+0:10}, {month+0:days}, {week+0:mon}.

`|%Y/%m/%d` after it chooses how it is written. A day the month does not have becomes its last day.
"""
import calendar
import re
from datetime import date, timedelta

WEEKDAYS = ("mon", "tue", "wed", "thu", "fri", "sat", "sun")
TOKEN = re.compile(r"\{(today|month|week)([+-]\d{1,4})?(?::([a-z]+|\d{1,2}))?(?:\|([^{}]+))?\}")
LOOKS_LIKE = re.compile(r"\{(?:today|month|week)[^{}]*\}")


def _month(today, shift):
    number = today.year * 12 + today.month - 1 + shift
    return date(number // 12, number % 12 + 1, 1)


def _one(found, today):
    base, shift, part, style = found[1], int(found[2] or 0), found[3], found[4]
    if base == "today" and not part:
        day = today + timedelta(days=shift)
    elif base == "week" and part in WEEKDAYS:
        day = today + timedelta(days=shift * 7 + WEEKDAYS.index(part) - today.weekday())
    elif base == "month" and part and (part in ("first", "last", "days") or part.isdigit() and int(part)):
        first = _month(today, shift)
        length = calendar.monthrange(first.year, first.month)[1]
        if part == "days":
            return str(length)
        day = first.replace(day={"first": 1, "last": length}.get(part) or min(int(part), length))
    else:
        raise ValueError(f"{found[0]} is not a date. Use {{today-1}}, {{month+0:first}}, {{month-1:last}}, {{month+0:10}}, {{month+0:days}} or {{week+0:mon}}")
    return day.strftime(style or "%Y-%m-%d")


def resolve(value, today: date):
    """`value` (text, or lists and objects that hold texts) with every relative date written out."""
    if isinstance(value, dict):
        return {key: resolve(item, today) for key, item in value.items()}
    if isinstance(value, list):
        return [resolve(item, today) for item in value]
    if not isinstance(value, str):
        return value
    text = TOKEN.sub(lambda found: _one(found, today), value)
    if left := LOOKS_LIKE.search(text):
        raise ValueError(f"{left[0]} is not a date this tool knows")
    return text
