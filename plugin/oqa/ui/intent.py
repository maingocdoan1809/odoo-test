"""Judge a hidden, locked or missing control by what the approved testcase requires on screen.

The exception type alone cannot tell a tool problem from a product defect. A field the testcase says must be there but the
view hides is a FAIL; the same field hidden because the script never set the condition the testcase states is a script
problem. The view's own expression decides, evaluated on the values on screen (meta.evaluate, three-valued):
  defect   the expression holds although every condition the testcase states is met   -> ProductDefect (FAIL)
  script   it holds because a stated condition is not set on screen yet                -> ScriptError (repair the script)
  unknown  it cannot be evaluated, or it does not hold                                 -> the previous behaviour (ToolError)
Controls the testcase does not require (a path, a preparation) keep the previous behaviour in every case.
"""
import re

from ..odoo import meta
from .diagnostics import expression_values
from .errors import ProductDefect, ScriptError

IDENT = re.compile(r"[A-Za-z_]\w*")
EMPTY = (None, False, "", "0", "False", "false")
NUMBERS = ("integer", "float", "monetary")


def _fold(value):
    return " ".join(str(value).split()).casefold()


def _keyed(raw):
    return {str(k): v for k, v in (raw or {}).items()}


def same(shown, wanted, selection=()):
    """The value on screen is the value the testcase states (a selection by its key or its label; empty equals empty)."""
    if shown in EMPTY and wanted in EMPTY:
        return True
    a, b = _fold(shown), _fold(wanted)
    if a == b:
        return True
    return any({a, b} <= {_fold(key), _fold(label)} for key, label in selection)


def judge(expr, values, when, selections=None):
    """("defect" | "script" | "unknown", sentence). `values` are the raw values the expression reads (see raw_values)."""
    if meta.evaluate(expr, values) is not True:
        return "unknown", ""
    names = list(dict.fromkeys(IDENT.findall(str(expr))))
    off = [n for n in names if n in when and not same(values.get(n), when[n], (selections or {}).get(n, ()))]
    if off:
        return "script", "; ".join(f"{n} is {values.get(n)!r} on screen but the testcase states {when[n]!r}" for n in off)
    shown = ", ".join(f"{n}={values[n]!r}" for n in names if n in values)
    return "defect", f"`{expr}` is true" + (f" ({shown})" if shown else "")


def raw_values(o, expr, when=()):
    """Values as Odoo's view expressions read them: selections by key, numbers as numbers, empty as False.
    Screen values first; fields the screen does not render come from the saved record (read-only, diagnosis only)."""
    values = dict(expression_values(o, expr))
    try:
        info = o.rpc.fields(o.model)
    except Exception:
        return values, {}
    selections = {n: info[n].get("selection") or [] for n in {*IDENT.findall(str(expr)), *when} if n in info}
    for name, value in list(values.items()):
        kind = (info.get(name) or {}).get("type")
        if isinstance(value, str):
            if value == "":
                values[name] = False
            elif kind == "selection":
                bare = value.strip('"')                          # Odoo's <select> options carry the key as JSON: "sale"
                values[name] = next((k for k, label in selections.get(name, []) if bare in (k, label)), value)
            elif kind in NUMBERS:
                try:
                    values[name] = float(value.replace(",", "").replace(" ", ""))
                except ValueError:
                    pass
    return values, selections


class Intent:
    """What the approved plan requires, per step: fields to fill or check, buttons to use, and the conditions it states."""

    def __init__(self, plan=None):
        plan = plan or {}
        checked, filled = _keyed(plan.get("expected_fields")), _keyed(plan.get("input_fields"))
        hidden = _keyed(plan.get("hidden_fields"))                 # the testcase says these must NOT be on screen
        self._fields = {n: (set(checked.get(n, [])) | set(filled.get(n, []))) - set(hidden.get(n, [])) for n in {*checked, *filled}}
        self._buttons = {n: {_fold(b) for b in names} for n, names in _keyed(plan.get("required_buttons")).items()}
        self._when = {n: dict(cond) for n, cond in _keyed(plan.get("when")).items() if isinstance(cond, dict)}

    @staticmethod
    def step_of(o):
        current = getattr(o, "current", None)
        return str(current["n"]) if current and current.get("n") is not None else None

    def requires_field_at(self, step, name):
        return step is not None and name in self._fields.get(str(step), ())

    def requires_field(self, o, name):
        return self.requires_field_at(self.step_of(o), name)

    def requires_button(self, o, *names):
        wanted = self._buttons.get(self.step_of(o) or "", set())
        return any(n and _fold(n) in wanted for n in names)

    def when(self, o):
        return self._when.get(self.step_of(o) or "", {})

    def _where(self, o):
        profile = getattr(o, "profile", "")
        return f" (profile {profile})" if profile else ""

    def _outcome(self, o, what, name, expr, mod, kind):
        """Raise ProductDefect or ScriptError when the testcase requires `name` and the expression hides or locks it."""
        when = self.when(o)
        values, selections = raw_values(o, expr, when)
        verdict, why = judge(expr, values, when, selections)
        if verdict == "script":
            raise ScriptError(f"{what} {name!r} is {mod} only because a condition the testcase states is not set yet: {why}. "
                              "Set it first, as the testcase says.", o.diagnose())
        if verdict == "defect":
            self._defect(o, what, name, mod, why, expr, kind)

    def _defect(self, o, what, name, mod, why, expr=None, kind=None):
        reason = f"{what} {name!r}, which the approved testcase requires, is {mod} on this screen{self._where(o)}: {why}"
        raise ProductDefect(reason, {"kind": kind or mod, "control": name, "expression": expr, "reason": reason,
                                     "step": self.step_of(o), "profile": getattr(o, "profile", "")})

    def field(self, o, name, mod):
        """The field is on the view but hidden (`invisible`) or locked (`readonly`) now."""
        if not self.requires_field(o, name):
            return
        view = o._form_meta() or {}
        entry = next((f for f in view.get("fields", []) if f["name"] == name), None)
        expr = (entry or {}).get(mod)
        if expr in EMPTY:
            return
        self._outcome(o, "Field", name, expr, "hidden" if mod == "invisible" else "read-only", mod)

    def absent(self, o, name):
        """The model has the field but the form view this profile gets never renders it."""
        if not self.requires_field(o, name):
            return
        view = o._form_meta()
        if not view or any(f["name"] == name for f in view.get("fields", [])):
            return
        try:
            known = name in o.rpc.fields(o.model)
        except Exception:
            known = False
        if known:
            self._defect(o, "Field", name, "not displayed", f"the form view of {o.model} has no field {name!r}", kind="absent")

    def env_gap(self, o, gap):
        """A group or a Settings option hides the field. A missing module stays BLOCKED."""
        dependency = gap.get("dependency") or {}
        name = str(dependency.get("field", "")).rpartition(".")[2]
        if name and dependency.get("kind") != "module" and self.requires_field(o, name):
            self._defect(o, "Field", name, "unavailable", gap["message"], kind="group")

    def button(self, o, name, label, entry):
        """The button is in the view but its `invisible` expression holds now."""
        expr = (entry or {}).get("invisible")
        if expr in EMPTY or not self.requires_button(o, name, label, (entry or {}).get("label")):
            return
        self._outcome(o, "Button", name or label, expr, "hidden", "invisible")
