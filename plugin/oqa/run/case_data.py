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
from . import prepared
from .data import verify
from .data.loader import Loader, scope_name


class CaseData:
    def __init__(self, sid, loader: Loader | None, report, folder=None):
        self.sid, self.loader, self.report, self.folder = sid, loader, report, folder
        self.logs = {}                                                   # scope -> what was loaded, for the report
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
            if swept["others"]:
                self.report(f"{swept['others']} test record(s) of another computer are in this database: a screen that counts everything shows them too")
            prepared.taken_back(self.folder, swept["left"], keep=self.loader.keep)
        except OqaError as error:
            self.reason = str(error)
            self.report(f"no data can be loaded: {self.reason}")

    def group(self, case_id, recipe):
        """The same for cases that need the same data on a screen that shows everything. None for a case that may run beside any other."""
        known = self.groups.get(case_id)
        if not known or known[0] is not recipe:
            group = None
            if scope.whole(recipe):
                text = json.dumps(recipe["data"])
                personal = ops.RUN_KEY in text or ops.TAG_KEY in text    # its records carry its own name
                same = {part: rows for part, rows in recipe["data"].items() if part != "from"}
                group = plan.key([same, self._how(recipe)]) + (case_id if personal else "")
            known = self.groups[case_id] = (recipe, group)
        return known[1]

    def load(self, case_id, recipe, state, resolve) -> str:
        """Make sure the data of the case is there. "" or the reason why it is not. `resolve(value)` writes out {run}, {tag} and {num}."""
        if not recipe.get("data"):
            return ""
        if self.reason:
            prepared.refused(self.folder, case_id, recipe["data"], self.reason)
            return self.reason
        group = self.group(case_id, recipe)
        key = state["run_key"] if not group or ops.RUN_KEY in json.dumps(recipe["data"]) else ""
        name = scope_name(self.sid, (group or case_id) + key)
        with self.guard:
            try:
                self._put(name, group, recipe, state, resolve)
                if name in self.logs:                                    # not after a restart on a screen that was kept: what is on disk is right
                    prepared.loaded(self.folder, case_id, name, self.logs[name])
            except (OqaError, ValueError) as error:
                prepared.refused(self.folder, case_id, recipe["data"], str(error))
                return f"the data of this case could not be loaded: {error}"
        state["data"] = name
        return ""

    def recheck(self, case_id, recipe, state) -> str:
        """After the case, before its result counts: is the data still what it was? "" or why the result proves nothing. What the case may have
        changed itself is only told."""
        if not (recipe or {}).get("data") or self.reason or not state.get("data"):
            return ""
        with self.guard:
            try:
                changes = self.loader.changes(state["data"])
            except OqaError as error:
                prepared.checked(self.folder, case_id, f"not possible: {error}")
                return f"the test data could not be checked after the case: {error}"
        if changes is None:
            prepared.checked(self.folder, case_id, "not possible: the data was loaded by an earlier run")
            return ""
        allowed, mine = set(recipe["data"].get("may_differ", [])), scope.writes(recipe)
        foreign = [c for c in changes if c["field"] not in allowed and not (mine and c["by"] in (None, self.loader.viewer.uid))]
        prepared.checked(self.folder, case_id, "changed" if foreign else "changed by the case" if changes else "same", map(verify.text, foreign or changes))
        if not changes and not mine and state["data"] == self.current:
            self.changed = False                                         # still as it was loaded: the next case can go on with it
        if not foreign:
            return ""
        return "the test data changed while the case ran, so its result proves nothing: " + "; ".join(map(verify.text, foreign[:3])) + (f" and {len(foreign) - 3} more" if len(foreign) > 3 else "")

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
        sources = recipe["data"].get("from", {})
        data = moments.resolve(resolve({part: rows for part, rows in recipe["data"].items() if part != "from"}), self.today)
        free, reuse = self._how(recipe)
        done = self.loader.load(name, data, free, reuse)
        if done["reused"] or done["hidden"] or done["again"]:
            self.report(f"data {name}: {done['made']} created, {done['again']} archived test records used again, {done['reused']} existing used, "
                        f"{done['hidden']} existing hidden until the case is over")
        self.logs[name] = prepared.log_of({**data, "from": sources}, self._stored(name, data))
        self._loaded(name, group, recipe)

    def _how(self, recipe):
        """(the fields that only are labels, whether existing records may be used). A case that writes gets records of its own."""
        return plan.labels(recipe, self.loader.prefix if self.loader else ""), not scope.writes(recipe)

    def _stored(self, name, data):
        """Only for the report: a case whose data is there runs, also when it cannot be read back."""
        try:
            return self.loader.show(name, data, prepared.SAMPLE)
        except OqaError as error:
            self.report(f"the data of {name} was loaded, but could not be read back for the report: {error}")
            return None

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
            left = self.loader.unload(name)
            self._tell_left(left)
            prepared.taken_back(self.folder, left, name)
            self.logs.pop(name, None)
        except OqaError as error:
            self.report(f"test data {name} is still there: {error}. The next run removes it")

    def _tell_left(self, left):
        archived = [line for line in left if line.endswith("only archived)")]
        if archived:
            self.report(f"{len(archived)} test record(s) are archived, because Odoo never deletes them. The next case uses them again")
        left = [line for line in left if line not in archived]
        for lines, then in (([line for line in left if "(" not in line], ". The next run tries again"), ([line for line in left if "(" in line], "")):
            if lines:                                                    # with a remark: it is final, nobody tries again
                self.report(f"{len(lines)} record(s) could not be taken back: {', '.join(lines[:5])}{then}")

    def end(self, keep=()):
        """Take everything back, except the scopes in `keep`: the AI still works on a screen that shows them."""
        if not self.loader:
            return
        with self.guard:
            for name in sorted((self.own | {self.current}) - {None} - set(keep)):
                self._remove(name)
            try:
                self.loader.close()
            except OqaError as error:
                self.report(f"the temporary server action is still there: {error}. The next run removes it")
