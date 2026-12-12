"""A shared wall-clock budget for a case and its browser, agent and replay."""
from time import monotonic

from .. import OqaError


class DeadlineExceeded(OqaError):
    pass


class Deadline:
    def __init__(self, seconds, label, parent=None, *, reserve=0, deferred=False):
        self.label = label
        self._budget = max(0, seconds - reserve)
        self._parent = parent
        self._started = not deferred
        self.end = None
        if not deferred:
            self.start()

    def start(self):
        if self.end is not None:
            return
        self._started = True
        self.end = monotonic() + self._budget
        if self._parent is not None and self._parent.end is not None:
            self.end = min(self.end, self._parent.end)

    def remaining(self):
        if not self._started:
            if self._parent is not None:
                return min(self._budget, self._parent.remaining())
            return self._budget
        rem = max(0, self.end - monotonic())
        if self._parent is not None:
            rem = min(rem, self._parent.remaining())
        return rem

    def check(self):
        if not self.remaining():
            raise DeadlineExceeded(f"{self.label} time limit reached")
