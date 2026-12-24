"""Finds existing records that already are what the script asks for, so that only what is missing is created.

A record fits when every field the script writes has that value. Free labels (a name the script made up and never looks for) do not count. When
in doubt nothing fits, and a record is created: a wrong match would falsify the result, a needless record only takes a moment.
"""
import collections
import json

from . import verify
from .values import LINKS, plain

LOOKUPS = 200                                                            # searches for one entry: beyond it, creating is quicker than looking
PAGE, PAGES = 200, 10
NOT_SEARCHED = ("html", "binary", "json", "properties", "reference")
EVERY = {"active_test": False}


class Reuse:
    """`marked(model, ids)`: those that are test data of some run and may be gone any moment."""

    def __init__(self, work, marked):
        self.work, self.setup, self.marked = work, work.setup, marked
        self.newest = {}                                                 # model -> (the last record chosen, whether one has to be created)

    def match(self, spec, rows, free) -> tuple[dict[int, int], dict[int, dict]]:
        """({row number: record}, {record: the fields it was matched by}) for the rows that have one. `rows` as the script writes them."""
        groups, found, asked = collections.OrderedDict(), {}, {}
        for n, row in enumerate(rows):
            wanted = self._wanted(spec["model"], {name: value for name, value in row.items() if name not in free}, n)
            if wanted:
                groups.setdefault(json.dumps(wanted, sort_keys=True), (wanted, []))[1].append(n)
        if len(groups) > LOOKUPS:
            return {}, {}
        for (values, picks), numbers in groups.values():
            for n, (record, row) in zip(numbers, sorted(self._fitting(spec["model"], values, picks, len(numbers)), key=lambda fit: fit[0])):
                found[n] = record
                asked[record] = row
        return found, asked

    def in_order(self, model, count, chosen) -> dict[int, int]:
        """Of `chosen`, {row number: record}, those that are as new as if all rows had been created one after the other: a screen may show the
        older of two equal records first, and numbers are given out in that order. After one that has to be created all others have to."""
        kept = {}
        for n in range(count):
            last, creating = self.newest.get(model, (0, False))
            if creating or chosen.get(n, 0) <= last:
                self.newest[model] = last, True
                self.work.taken[model].discard(chosen.get(n))
            else:
                kept[n] = chosen[n]
                self.newest[model] = chosen[n], False
        return kept

    def _wanted(self, model, row, n):
        """(field values, borrowed fields) an existing record must have, or None when none can be looked for."""
        fields, values, picks = self.setup.fields(model), {}, {}
        for name, value in row.items():
            kind = fields[name]["type"]
            if isinstance(value, dict) and "pick" in value:
                picks[name] = value
                continue
            if isinstance(value, dict) and self.work.is_new(value, n):
                return None                                              # nothing can point to a record that does not exist yet
            if value and (isinstance(value, list) or kind in NOT_SEARCHED):
                return None
            values[name] = self.work.resolved(kind, value, n) or (0 if kind in ("integer", "float", "monetary") else False)
        return (values, picks) if picks or set(values) - {"active"} else None

    def _fitting(self, model, values, picks, needed):
        if "active" in self.setup.fields(model):                          # an archived record stays archived, unless the script asks for one
            values = {"active": True, **values}
        return self._search(model, values, picks, needed)

    def again(self, model, rows, numbers, kept, prefix) -> dict[int, int]:
        """{row number: record} out of `kept`, {id: fields}: archived test records whose every field the script writes anew, so that nothing of
        their last use is left. Where a record with the same test name is there already, only the newest will do: a script finds that one."""
        fields = self.setup.fields(model)
        if not kept or "active" not in fields:
            return {}
        context = {"context": {**self.setup.user_context, **EVERY}}
        free = self.setup.call(model, "search", [[["id", "in", sorted(kept)], ["active", "=", False]]], {"order": "id desc", **context})
        free = [record for record in free if record not in self.marked(model, free)]
        found, later = {}, []
        for n in numbers:
            row = rows[n]
            named = [[name, "=", text] for name, value in row.items() if fields[name]["type"] == "char" and isinstance(value, str) and prefix
                     and (text := value.replace("{n}", str(n))).startswith(prefix)]
            if not free or not row.get("active", True) or len(found) + len(later) >= LOOKUPS:
                break
            newest = self.setup.call(model, "search", [["|"] * (len(named) - 1) + named], {"order": "id desc", "limit": 1, **context}) if named else []
            if not newest:
                later.append(n)
            elif newest[0] in free and set(kept[newest[0]]) <= {*row, "active"}:
                found[n] = newest[0]
                free.remove(newest[0])
        for n in later:                                                  # a name nobody has: any of them can take it
            if record := next((r for r in reversed(free) if set(kept[r]) <= {*rows[n], "active"}), None):
                found[n] = record
                free.remove(record)
        return found

    def _search(self, model, values, picks, needed):
        fields, found = self.setup.fields(model), []
        names = [*values, *picks]
        domain = [[name, "=", value] for name, value in values.items()]
        for page in range(PAGES):
            rows = self.setup.call(model, "search_read", [domain, names], {"order": "id desc", "limit": PAGE, "offset": page * PAGE, "context": {**self.setup.user_context, **EVERY}})
            taken = self.work.taken[model] | (self.marked(model, [row["id"] for row in rows]) if rows else set())
            for row in rows:
                here = {name: plain(row[name]) if fields[name]["type"] in LINKS else row[name] for name in names}
                if row["id"] in taken or not all(verify.same(fields[name]["type"], value, here[name]) for name, value in values.items()):
                    continue
                if self.work.claim({name: (pick, here[name]) for name, pick in picks.items()}):
                    self.work.taken[model].add(row["id"])
                    found.append((row["id"], here))
                    if len(found) == needed:
                        return found
            if len(rows) < PAGE:
                break
        return found
