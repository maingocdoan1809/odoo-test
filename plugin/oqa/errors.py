"""Errors the user or the agent can act on, and the exit codes the CLI returns."""

OK = 0
USAGE = 2
MISSING = 3
FAILED = 10
BLOCKED = 11
INCOMPLETE = 12     # everything that ran passed, but some ready cases have no approved recipe yet: they are not tested
PAUSED = 20


class OqaError(Exception):
    """A problem with a message that says what to do next. `code` becomes the exit code."""

    def __init__(self, message, code=USAGE):
        super().__init__(message)
        self.code = code
