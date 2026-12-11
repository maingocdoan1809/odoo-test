"""Odoo's own Form (odoo/tests/form.py) replayed over RPC: the state of a form while a script fills it.

Same engine as Odoo's server-side test helper, so every module's onchange, compute and default behaves as it does on screen:
  - the values and the set of changed fields are kept; modifiers are evaluated on demand, never cached;
  - `set` reports what Form would refuse (a readonly or invisible field), then calls `onchange` with the changed fields
    only and merges the answer, including the fields the onchange moved;
  - `missing_required` follows Form.save: an empty required field that is neither invisible nor a boolean.
What Form leaves out and this adds: the domain of a many2one is evaluated and the chosen record is checked against it.
Nothing is written: `onchange`, `default_get`, `name_search` and `search_count` are read calls. Every result is a finding
(a warning for the human), never an exception: the run and its verdict do not depend on the simulation.
"""
import re

from . import meta

LISTS = ("one2many", "many2many")
NUMBERS = ("integer", "float", "monetary")
PLAIN = re.compile(r"-?\d+(\.\d+)?|-?\d{1,3}(,\d{3})+(\.\d+)?")


def finding(code, field, message, **extra):
    return {"code": code, "field": field, "message": message, **extra}


def _fold(value):
    return " ".join(str(value).split()).casefold()


def _lines(current, commands):
    """x2many value after Odoo's commands (0 create, 1 update, 2 delete, 3 unlink, 4 link, 5 clear, 6 set); ids or None."""
    ids = list(current or [])
    for cmd in commands:
        code = cmd[0] if isinstance(cmd, (list, tuple)) and cmd else None
        if code == 0:
            ids.append(None)
        elif code in (2, 3) and cmd[1] in ids:
            ids.remove(cmd[1])
        elif code == 4 and cmd[1] not in ids:
            ids.append(cmd[1])
        elif code == 5:
            ids = []
        elif code == 6:
            ids = list(cmd[2])
    return ids


class FormSim:
    def __init__(self, rpc, model, view, *, context=None, record_id=None):
        self.rpc, self.model, self.record_id = rpc, model, record_id
        self.fields = {f["name"]: f for f in view.get("fields", [])}
        self.context = dict(context or {})
        self.values, self.changed, self.moved = {}, set(), set()
        self.touched = set()                  # fields the script set (a new record marks every field changed, so `changed` cannot say)
        self.names = {}                       # many2one id -> display name seen
        self.warnings = []                    # what onchange said to the user (title, message)
        self.unresolved = set()               # fields the script set that the simulation could not follow

    # -- loading ---------------------------------------------------------------------------------------------------
    def _ctx(self):
        return {**(getattr(self.rpc, "user_context", None) or {}), **self.context}

    def _blank(self, name):
        kind = self.fields[name].get("type")
        return [] if kind in LISTS else 0 if kind in ("integer", "float") else False

    def open(self):
        """A saved record is read. A new one is a single onchange with no field: the server adds the defaults, computes the
        rest and returns every field of the view (web's onchange docstring; Form._init_from_defaults). Form then marks
        every field of a new record as changed, so later onchange calls send all its values; a saved record sends only edits."""
        names = list(self.fields)
        if self.record_id:
            row = (self.rpc.call(self.model, "read", [[self.record_id]], {"fields": names}) or [{}])[0]
            self.values = {n: self._plain(n, v) for n, v in row.items() if n in self.fields}
        else:
            self._onchange(None)
        for name in names:
            self.values.setdefault(name, self._blank(name))
        self.changed, self.moved, self.touched = (set() if self.record_id else set(names)), set(), set()
        return self

    def _plain(self, name, value):
        """What the simulation keeps: a many2one as its id (its name remembered), an x2many as a list of ids."""
        kind = self.fields[name].get("type")
        if kind == "many2one":
            if isinstance(value, dict):
                value = [value.get("id"), value.get("display_name")]
            if isinstance(value, (list, tuple)) and value:
                self.names[value[0]] = value[1] if len(value) > 1 else self.names.get(value[0])
                return value[0]
            return value or False
        if kind in LISTS:
            if value and all(isinstance(c, (list, tuple)) for c in value):
                return _lines(self.values.get(name), value)
            return list(value or [])
        return value

    # -- modifiers ---------------------------------------------------------------------------------------------------
    def _eval_context(self):
        rid = self.record_id or False
        return {"id": rid, "active_id": rid, "active_ids": [rid] if rid else [], "active_model": self.model, **self.context}

    def state(self, name, modifier):
        """True / False / None (unknown) for a modifier of a field on the values held now."""
        return meta.evaluate(self.fields[name].get(modifier), self.values, self._eval_context())

    def snapshot(self):
        """Per field: value, the three modifiers now (None = unknown), and for a many2one the domain Odoo offers its choices from."""
        return {n: {"value": self.values.get(n), "invisible": self.state(n, "invisible"), "readonly": self.state(n, "readonly"),
                    "required": self.state(n, "required"),
                    **({"domain": self.domain_of(n)} if f.get("type") == "many2one" else {})} for n, f in self.fields.items()}

    def domain_of(self, name):
        """The domain the view or the field puts on a many2one, evaluated on the values held now; None when unknown."""
        text = self.fields[name].get("domain")
        if text in (None, False, ""):
            return []
        value = meta.value_of(text, self.values, self._eval_context()) if isinstance(text, str) else text
        return [list(t) if isinstance(t, tuple) else t for t in value] if isinstance(value, (list, tuple)) else None

    # -- onchange ----------------------------------------------------------------------------------------------------
    def _spec(self):
        return {n: ({"fields": {"display_name": {}}} if f.get("type") == "many2one" else {}) for n, f in self.fields.items()}

    def _onchange(self, name):
        """Form._perform_onchange: only the changed fields go in; what comes back is merged and marked as changed."""
        payload = {n: self.values[n] for n in self.changed if n in self.values and self.fields[n].get("type") not in LISTS}
        args = [[self.record_id] if self.record_id else [], payload, [name] if name else [], self._spec()]
        answer = self.rpc.call(self.model, "onchange", args, {"context": self._ctx()}) or {}
        if answer.get("warning"):
            self.warnings.append(answer["warning"])
        for field, value in (answer.get("value") or {}).items():
            if field in self.fields:
                self.values[field] = self._plain(field, value)
                self.changed.add(field)
                self.moved.add(field)
        return answer

    # -- setting a value ---------------------------------------------------------------------------------------------
    def _resolve(self, name, value, out):
        """(True, plain value) or (False, None) when the simulation cannot follow what the script typed."""
        kind = self.fields[name].get("type")
        if kind in LISTS:
            return False, None
        if kind == "many2one":
            if isinstance(value, int) and not isinstance(value, bool):
                return True, value
            rows = self._search(self.fields[name].get("relation"), str(value), self.domain_of(name) or [])
            exact = [r for r in rows if _fold(r[1]) == _fold(value)]
            pick = exact[0] if len(exact) == 1 else rows[0] if len(rows) == 1 else None
            if pick is None:
                return False, None
            self.names[pick[0]] = pick[1]
            return True, pick[0]
        if kind == "selection":
            options = self.fields[name].get("selection") or []
            key = next((k for k, label in options if _fold(value) in (_fold(k), _fold(label))), None)
            if key is None and options:
                out.append(finding("bad_selection", name, f"{value!r} is not a choice of {name}: "
                                   + ", ".join(f"{k}={label}" for k, label in options[:12]) + "."))
                return False, None
            return True, key if key is not None else value
        if kind == "boolean":
            return True, bool(value)
        if kind in NUMBERS and isinstance(value, str):
            try:
                return True, float(value.replace(",", ""))
            except ValueError:
                return False, None
        return True, value.isoformat() if hasattr(value, "isoformat") else value

    def _search(self, relation, text, domain):
        """name_search takes the domain as `args` up to Odoo 18 and as `domain` after it."""
        kwargs = {"name": text, "operator": "ilike", "limit": 8, "context": self._ctx()}
        try:
            return self.rpc.call(relation, "name_search", [], {**kwargs, "args": domain}) or []
        except Exception:
            return self.rpc.call(relation, "name_search", [], {**kwargs, "domain": domain}) or []

    def set(self, name, value):
        """Form.__setitem__ then onchange. Returns the findings; never raises for what the script did."""
        field = self.fields.get(name)
        if field is None:
            return [finding("not_in_view", name, f"{name!r} is not in the form view of {self.model}.")]
        out = []
        for modifier, code in (("readonly", "set_readonly"), ("invisible", "set_hidden")):
            if self.state(name, modifier) is True:
                out.append(finding(code, name, f"{name!r} is {'read-only' if modifier == 'readonly' else 'hidden'} when the script sets it: "
                                   f"`{field.get(modifier)}`.", expression=field.get(modifier)))
        before = len(self.warnings)
        ok, plain = self._resolve(name, value, out)
        if not ok:
            self.unresolved.add(name)
            return out
        self.unresolved.discard(name)
        self.values[name] = plain
        self.changed.add(name)
        self.touched.add(name)
        self.moved.discard(name)
        if field.get("type") == "many2one" and plain:
            out += self._not_selectable(name, plain)
        self._onchange(name)
        out += [finding("onchange_warning", name, f"onchange of {name} warned: {w.get('title', '')} {w.get('message', '')}".strip())
                for w in self.warnings[before:] if isinstance(w, dict)]
        return out

    def _not_selectable(self, name, record):
        """Form never checks it; the web client only offers records of the domain, so a chosen record outside it is a finding."""
        domain = self.domain_of(name)
        if domain is None:
            return []
        try:
            count = self.rpc.call(self.fields[name].get("relation"), "search_count", [domain + [["id", "=", record]]],
                                  {"context": self._ctx()})
        except Exception:
            return []
        if count == 0:
            return [finding("not_selectable", name, f"{self.names.get(record, record)!r} is not offered for {name} by its domain "
                            f"{domain!r} on the values held now.", domain=domain)]
        return []

    # -- checks ------------------------------------------------------------------------------------------------------
    def missing_required(self):
        """Form._get_values('save'): an empty required field that is not invisible, not a boolean and not a list."""
        found = []
        for name, field in self.fields.items():
            if field.get("type") in LISTS or field.get("type") == "boolean":
                continue
            if self.values.get(name) in (False, None, "") and self.state(name, "invisible") is not True \
                    and self.state(name, "column_invisible") is not True and self.state(name, "required") is True:
                found.append(finding("required_missing", name, f"{name!r} is required ({field.get('required')}) and empty at save.",
                                     expression=field.get("required")))
        return found

    def drift(self, shown):
        """Fields the simulation predicts (set by the script or moved by onchange) against what the screen shows (`shown`)."""
        out = []
        for name in sorted((self.moved | self.touched) - self.unresolved):
            if name not in shown or name not in self.fields:
                continue
            want, text = self._display(name), shown[name]
            if want is None or text is None or isinstance(text, bool) != isinstance(want, bool):
                continue
            if not self._same(name, want, text):
                out.append(finding("onchange_drift", name, f"After the onchange of the form, Odoo says {name} is {want!r} "
                                   f"but the screen shows {text!r}. Either the screen was read before the onchange finished, "
                                   "or the client changed the value on its own.", expected=want, actual=text))
        return out

    def _display(self, name):
        kind, value = self.fields[name].get("type"), self.values.get(name)
        if kind in LISTS or kind in ("date", "datetime", "binary", "html", "image"):
            return None
        if kind == "many2one":
            return self.names.get(value) if value else ""
        if kind == "selection":
            return next((label for key, label in self.fields[name].get("selection") or [] if key == value), "" if not value else None)
        return value if value not in (False, None) or kind == "boolean" else ""

    @staticmethod
    def _same(name, want, text):
        if isinstance(want, bool):
            return want == text
        if isinstance(want, (int, float)):
            if not isinstance(text, str) or not PLAIN.fullmatch(text.strip()):
                return True                                    # a locale format we do not parse: no opinion
            return abs(float(text.replace(",", "")) - float(want)) < 1e-6
        a, b = _fold(want), _fold(text)
        return a == b or (bool(a) and a in b)


def plan(rpc, model, view, steps, *, record_id=None, context=None):
    """Dry run for `oqa form plan`: open the form, apply the (field, value) pairs in order, report state and findings."""
    sim = FormSim(rpc, model, view, context=context, record_id=record_id).open()
    log = []
    for name, value in steps:
        log.append({"set": name, "value": value, "findings": sim.set(name, value), "moved": sorted(sim.moved - {name})})
        sim.moved = set()
    return {"model": model, "steps": log, "required_missing": sim.missing_required(), "warnings": sim.warnings,
            "fields": sim.snapshot()}
