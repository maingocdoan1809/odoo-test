"""oqa v2: Odoo testcase workbooks -> reviewed analysis -> parallel UI runs -> evidence, verdicts and replayable Python scripts."""
__version__ = "2.0.0"


class OqaError(Exception):
    """A problem the user or the agent can act on. The message says what to do."""
