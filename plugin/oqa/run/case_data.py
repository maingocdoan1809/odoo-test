"""Which data is in the database during a run, and for which case.

A case that only sees its own records gets them under a scope of its own. Cases that see everything share one scope per set of data: it is
loaded when the first of them starts, again when a case may have changed it, and gives way to the next set.
"""
import json
import threading
from datetime import date

from ..errors import OqaError
from ..recipe import data as plan
from ..recipe import moments, ops, scope
from .data.loader import Loader, scope_name


class CaseData:
    def __init__(self, sid, loader: Loader | None, report):
        self.sid, self.loader, self.report = sid, loader, report
        self.guard, self.today = threading.Lock(), None
        self.current, self.changed = None, False                         # the shared scope in the database, and whether a case may have changed it
        self.groups = {}                                                 # case id -> (recipe, group): asked many times a second
        self.own = set()                                                 # scopes of single cases
        self.reason = ""                                                 # why no data can be loaded in this run

    def begin(self):
        if not self.loader:
            return
        try:
            self.today = date.fromisoformat(self.loader.open().about["today"])
            swept = self.loader.sweep()
            if swept["found"]:
                self.report(f"removed {swept['found']} test record(s) an earlier run left behind")
            self._tell_left(swept["left"])
        except OqaError as error:
            self.reason = str(error)
            self.report(f"no data can be loaded: {self.reason}")

    def group(self, case_id, recipe):
        """The same for cases that need the same data on a screen that shows everything. None for a case that may run beside any other."""
        known = self.groups.get(case_id)
        if not known or known[0] is not recipe:
            group = None
            if scope.whole(recipe):
                personal = ops.RUN_KEY in json.dumps(recipe["data"])     # its records carry the key of its attempt
                group = plan.key(recipe["data"]) + (case_id if personal else "")
            known = self.groups[case_id] = (recipe, group)
        return known[1]

    def load(self, case_id, recipe, state, resolve) -> str:
        """Make sure the data of the case is there. "" or the reason why it is not. `resolve(value)` writes out {run} and {num}."""
        if not recipe.get("data"):
            return ""
        if self.reason:
            return self.reason
        group = self.group(case_id, recipe)
        key = state["run_key"] if not group or ops.RUN_KEY in json.dumps(recipe["data"]) else ""
        name = scope_name(self.sid, (group or case_id) + key)
        with self.guard:
            try:
                self._put(name, group, recipe, state, resolve)
            except (OqaError, ValueError) as error:
                return f"the data of this case could not be loaded: {error}"
        state["data"] = name
        return ""

    def _put(self, name, group, recipe, state, resolve):
        before = state.get("data")
        if before == name and state["cursor"] and self.loader.has(name):  # it goes on where it stopped, on the screen that shows this data
            self._loaded(name, group, recipe)
            return
        if before and before != name:
            self._remove(before)
        if group and name == self.current and not self.changed:
            self._loaded(name, group, recipe)
            return
        if group and self.current and self.current != name:
            self._remove(self.current)
        self.loader.load(name, moments.resolve(resolve(recipe["data"]), self.today))
        self._loaded(name, group, recipe)

    def _loaded(self, name, group, recipe):
        if group:
            self.current, self.changed = name, not scope.shares(recipe)
        else:
            self.own.add(name)

    def is_current(self, case_id, recipe) -> bool:
        return self.current is not None and self.current == scope_name(self.sid, self.group(case_id, recipe) or "")

    def done(self, state):
        """The case needs its data no more. Shared data stays for the next case that needs the same."""
        with self.guard:
            if state.get("data") in self.own:
                self._remove(state["data"])

    def _remove(self, name):
        self.own.discard(name)
        if name == self.current:
            self.current = None
        try:
            self._tell_left(self.loader.unload(name))
        except OqaError as error:
            self.report(f"test data {name} is still there: {error}. The next run removes it")

    def _tell_left(self, left):
        if left:
            self.report(f"Odoo refused to delete {len(left)} test record(s): {', '.join(left[:5])}. The next run tries again")

    def end(self, keep=()):
        """Take everything back, except the scopes in `keep`: the AI still works on a screen that shows them."""
        if not self.loader:
            return
        with self.guard:
            for name in sorted((self.own | {self.current}) - {None} - set(keep)):
                self._remove(name)
            self.loader.close(keep=bool(keep))
