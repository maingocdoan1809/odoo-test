"""A shared wall-clock budget for a case and its browser, agent and replay."""
from time import monotonic

from .. import OqaError


class DeadlineExceeded(OqaError):
    pass


class Deadline:
    def __init__(self, seconds, label, parent=None, *, reserve=0):
        self.label = label
        self.end = monotonic() + seconds - reserve
        if parent is not None:
            self.end = min(self.end, parent.end)

    def remaining(self):
        return max(0, self.end - monotonic())

    def check(self):
        if not self.remaining():
            raise DeadlineExceeded(f"{self.label} time limit reached")
