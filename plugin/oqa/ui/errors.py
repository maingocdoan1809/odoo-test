"""Errors and text helpers shared by the Odoo session and its checks."""
import re

from .. import OqaError

ANSWER_S = 45.0         # max wait, in seconds, for an answer of Odoo that decides something: a slow Odoo is not a finding


class ToolError(OqaError):
    def __init__(self, message, diagnosis=None):
        super().__init__(message)
        self.diagnosis = diagnosis or {}


class ScriptError(ToolError):
    """The script asks for something the record or model on screen cannot have: a repair of the script, never a verdict."""


class FixtureNeeded(ToolError):
    def __init__(self, o, model, domain, *, field=None, reason=""):
        operation = (model, "create")
        rpc = operation in (o.setup_allowed or ()) and not ({operation, (model, "*")} & o.under_test)
        recovery = f"Use data.create({model!r}, ...) inside o.setup() to create a fresh fixture." if rpc else "Prepare the fixture on the Odoo UI before the first check."
        super().__init__(f"{reason or f'Not enough accessible {model} records for {domain!r}.'} {recovery}",
                         {"model": model, "domain": domain, "field": field, "fixture_recovery": recovery})


class FileNeeded(ToolError):
    def __init__(self, name, supported):
        formats = ", ".join(supported)
        super().__init__(f"Input file {name!r} is missing. Generate it from the approved testcase data before the first step "
                         f"with data.file({name!r}, text=...). Supported text formats: {formats}.",
                         {"file": name, "fixture_recovery": "Generate the missing input file from the approved testcase data."})


class NoMatch(ToolError):
    """No visible record has the requested text."""


class SaveAccepted(ToolError):
    """A save the step expects to be refused went through."""


class ExpectFailed(OqaError):
    def __init__(self, message, expected=None, actual=None):
        super().__init__(message)
        self.expected, self.actual = expected, actual


class ProductDefect(ExpectFailed):
    """The screen lacks, hides or locks a control the approved testcase requires: a FAIL the tool can prove from the view
    (`proof` names the control, the modifier expression and the values that make it so), never a repair of the script."""

    def __init__(self, message, proof=None):
        super().__init__(message, "operable on screen", (proof or {}).get("reason"))
        self.proof = proof or {}


class Blocked(OqaError):
    def __init__(self, message, *, dependency=None):
        super().__init__(message)
        self.dependency = dependency


class SettingMissing(Blocked):
    """An Odoo environment prerequisite hides the target control."""


MONEY = r"(?:[A-Z]{3}\b|[$¢£¤¥฿\u20a0-\u20cf])"


# Titles of Odoo's error dialogs that do not say whether the server did the work
NO_ANSWER = "timeout|expired|タイムアウト|期限切れ|hết hạn|hết thời gian"


def norm(text):
    return re.sub(r"\s+", " ", str(text if text is not None else "")).strip()


def exact_text(text, flags=0):
    """A pattern for an element whose whole text is `text`, however its whitespace is laid out."""
    return re.compile(r"^\s*" + r"\s+".join(map(re.escape, str(text).split())) + r"\s*$", flags)


def number_on_screen(text, decimal=".", thousands=",", *, monetary=False):
    """The number a text shows in a language, or None. `1,5` is 1.5 in Vietnamese and no number in English: digits are never glued together.
    A plain `1500.5`, as a testcase or a number input writes it, is read in every language where it cannot mean something else."""
    value = norm(text)
    if monetary:
        value = re.sub(rf"^([+-]?)\s*{MONEY}\s*|\s*{MONEY}$", r"\1", value)
    group = "(?:" + "|".join([re.escape(thousands), " "] if thousands.strip() else [" "]) + ")"
    whole = rf"[+-]?(?:\d{{1,3}}(?:{group}\d{{2,3}})*{group}\d{{3}}|\d+)"
    found = re.fullmatch(rf"({whole})(?:{re.escape(decimal)}(\d+))?", value)
    if found:
        return float(re.sub(r"[^\d+-]", "", found[1]) + "." + (found[2] or "0"))
    return float(value) if re.fullmatch(r"[+-]?\d*\.\d+", value) else None


def _num(text, decimal=".", thousands=",", *, monetary=False):
    value = str(text)
    if monetary:
        value = re.sub(rf"^([+-]?)\s*{MONEY}\s*|\s*{MONEY}$", r"\1", norm(text))
    if thousands and thousands != decimal:
        value = value.replace(thousands, "")
    try:
        return float(norm(value).replace(" ", "").replace(decimal or ".", "."))
    except ValueError:
        return None
