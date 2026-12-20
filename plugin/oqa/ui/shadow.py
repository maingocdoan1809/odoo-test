"""The form simulation (odoo.formsim) running beside the real run, for warnings only.

Every `o.form.set` is replayed into a FormSim built from the same view the screen shows. It answers, as Odoo's Form
would: was the field readonly or hidden when set, did its onchange warn, is the chosen record outside the field's
domain, and does the screen show what Odoo's onchange computed (a value read before the onchange finished, or changed
by the client on its own). Findings go to the step and to result.json; they never raise, never change the verdict and
never reach the agent as a failure. Any error stops the simulation for the rest of the run (one `shadow_stopped`).
"""
import ast
import os

from ..odoo.formsim import FormSim, finding


def action_defaults(rpc, xmlid):
    """The `default_*` keys of the window action `xmlid` whose value is a plain literal ({'default_kind': 'service'}):
    Odoo's client opens a new record with them. {} when no action is known (opened by menu) or its context is unreadable."""
    if not xmlid:
        return {}
    try:
        text = ((rpc.action(xmlid) or {}).get("context") or "").strip()
        node = ast.parse(text, mode="eval").body if text else None
    except Exception:                                   # noqa: BLE001 - a context the tool cannot read is no context
        return {}
    found = {}
    for key, value in zip(node.keys, node.values) if isinstance(node, ast.Dict) else ():
        try:
            if str(ast.literal_eval(key)).startswith("default_"):
                found[ast.literal_eval(key)] = ast.literal_eval(value)
        except Exception:                               # noqa: BLE001 - e.g. {'default_user': uid}: not a literal, left out
            continue
    return found


class Shadow:
    def __init__(self, o):
        self.o = o
        self.sim, self.key = None, None
        self.off = os.environ.get("OQA_SHADOW", "1") == "0"

    def reset(self):
        """A new, saved or discarded form: the next set starts from Odoo's defaults again."""
        self.sim = self.key = None

    def _sim(self):
        o = self.o
        view = o._form_meta() if o.form.row is None else None
        if not view or not o.model:
            return None
        key = (o.model, o.form.record_id(), o.page.url)
        if self.sim is None or self.key != key:
            self.sim = FormSim(o.rpc, o.model, view, context=None if key[1] else action_defaults(o.rpc, getattr(o, "action_xmlid", None)), record_id=key[1]).open()
            self.key = key
        return self.sim

    def emit(self, findings):
        o, step = self.o, (self.o.current or {})
        have = {(f["code"], f["field"], f["message"]) for f in o.log.setdefault("findings", [])}
        for item in findings:
            if (item["code"], item["field"], item["message"]) in have:
                continue
            item = {**item, "step": step.get("n")}
            o.log["findings"].append(item)
            if step:
                step.setdefault("findings", []).append(item)

    def _guard(self, field, action):
        if self.off:
            return
        try:
            self.emit(action() or [])
        except Exception as err:                       # noqa: BLE001 - a simulation must never break the run
            self.off = True
            self.emit([finding("shadow_stopped", field, f"The form simulation stopped: {type(err).__name__}: {err}")])

    def after_set(self, name, value):
        """Replay one value the script set, and compare the screen (settled) with what Odoo's onchange computed."""
        def action():
            sim = self._sim()
            if sim is None:
                return []
            sim.moved = set()
            return sim.set(name, value) + sim.drift(self.o.form.values())
        self._guard(name, action)

    def after_line(self, table, values, new, index):
        """Replay a row the script added (`new`) or edited (`index`, None = the only row) in a table, then compare the parent's totals."""
        def action():
            sim = self._sim()
            if sim is None:
                return []
            sim.moved = set()
            found = sim.add_line(table, values) if new else sim.set_line(table, index or 0, values)
            return found + sim.drift(self.o.form.values())
        self._guard(table, action)

    def followed(self, name):
        """A value filled without a known input (the first choice the form offers): the simulation stops comparing it."""
        if self.sim is not None:
            self.sim.unresolved.add(name)

    def before_save(self, *, expect_error=False):
        """Required fields still empty on screen: what Odoo's Form refuses at save. A refused save the step expects is no finding."""
        def action():
            if expect_error or self.sim is None:
                return []
            shown = self.o.form.values()
            return [f for f in self.sim.missing_required()
                    if f["field"] not in self.sim.unresolved and shown.get(f["field"], "") in ("", False, None)]
        self._guard("", action)
