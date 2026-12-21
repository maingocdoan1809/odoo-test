"""Odoo's own Form (odoo/tests/form.py) replayed over RPC: the state of a form while a script fills it.

Same engine as Odoo's server-side test helper, so every module's onchange, compute and default behaves as it does on screen:
  - the values and the set of changed fields are kept; modifiers are evaluated on demand, never cached;
  - `set` reports what Form would refuse (a readonly or invisible field), then calls `onchange` with the changed fields
    only and merges the answer, including the fields the onchange moved;
  - one2many / many2many rows are kept as Form keeps them (formlines.LineSet) and travel as create/update/link commands;
    a row is added or edited with `add_line` / `set_line`, and the parent's onchange answers (totals, row defaults);
  - `missing_required` checks the field's own visibility at save, independently of its enclosing layout (web client).
What Form leaves out and this adds: the domain of a many2one is evaluated and the chosen record is checked against it.
Nothing is written: `onchange`, `web_read`, `read`, `name_search` and `search_count` are read calls. Every result is a finding
(a warning for the human), never an exception: the run and its verdict do not depend on the simulation.
"""
import datetime as dt
import re

from . import meta
from .formlines import LineSet
from .formrow import _fold, fill_row, finding, same_display

_ISO = re.compile(r"^\d{4}-\d{2}-\d{2}( \d{2}:\d{2}(:\d{2})?)?$")
LISTS = ("one2many", "many2many")
NUMBERS = ("integer", "float", "monetary")


class FormSim:
    def __init__(self, rpc, model, view, *, context=None, record_id=None):
        self.rpc, self.model, self.record_id = rpc, model, record_id
        self.fields = {f["name"]: f for f in view.get("fields", [])}
        self.context = dict(context or {})
        self.values, self.changed, self.moved = {}, set(), set()
        self.touched = set()                  # fields the script set (a new record marks every field changed, so `changed` cannot say)
        self.names = {}                       # (comodel, record id) -> display name seen
        self.warnings = []                    # what onchange said to the user (title, message)
        self.unresolved = set()               # fields (or `table.field`) the script set that the simulation could not follow

    # -- field metadata: the form's own fields, or the columns of one of its tables --------------------------------------
    def _sub(self, table):
        """Columns of an x2many as the web client edits them: the list view, else the form a row opens in, else the cards."""
        return self._sub_of(self.fields[table])

    def _meta(self, scope):
        return self._sub(scope) if scope else self.fields

    @staticmethod
    def _name_key(info, name, record_id, scope):
        return (info.get("relation") or (scope, name), record_id)

    def _ctx(self):
        return {**(getattr(self.rpc, "user_context", None) or {}), **self.context}

    def _blank(self, name):
        kind = self.fields[name].get("type")
        return LineSet(many2many=kind == "many2many") if kind in LISTS else 0 if kind in ("integer", "float") else False

    # -- loading ---------------------------------------------------------------------------------------------------
    def open(self):
        """A saved record is read. A new one is a single onchange with no field: the server adds the defaults, computes the
        rest and returns every field of the view (web's onchange docstring; Form._init_from_defaults). Form then marks
        every field of a new record as changed, so later onchange calls send all its values; a saved record sends only edits."""
        names = list(self.fields)
        if self.record_id:
            try:
                row = self.rpc.call(self.model, "web_read", [[self.record_id]], {"specification": self._spec(), "context": self._ctx()})[0]
            except Exception:
                row = (self.rpc.call(self.model, "read", [[self.record_id]], {"fields": names}) or [{}])[0]
            self.values = {n: self._plain(n, v) for n, v in row.items() if n in self.fields}
        else:
            self._onchange(None)
        for name in names:
            self.values.setdefault(name, self._blank(name))
        self.changed, self.moved, self.touched = (set() if self.record_id else set(names)), set(), set()
        return self

    def _plain(self, name, value, scope=None, current=None):
        """What the simulation keeps: a many2one as its id (its name remembered), an x2many as a LineSet."""
        info = self._meta(scope).get(name) or {}
        kind = info.get("type")
        if kind == "many2one":
            if isinstance(value, dict):
                value = [value.get("id"), value.get("display_name")]
            if isinstance(value, (list, tuple)) and value:
                if len(value) > 1 and isinstance(value[1], str):
                    self.names[self._name_key(info, name, value[0], scope)] = value[1]
                return value[0]
            return value or False
        if kind in LISTS and not scope:
            value = value or []
            if value and all(isinstance(c, (list, tuple)) for c in value):          # x2many commands, not rows
                target = current if isinstance(current, LineSet) else LineSet(many2many=kind == "many2many")
                target.apply(value, lambda key, v: self._plain(key, v, name))
                return target
            if isinstance(current, LineSet) and not value:
                return current
            return LineSet([({**row, **{k: self._plain(k, v, name) for k, v in row.items() if k != "id"}} if isinstance(row, dict) else row)
                            for row in value], many2many=kind == "many2many")
        return value

    # -- modifiers ---------------------------------------------------------------------------------------------------
    def _eval_context(self):
        rid = self.record_id or False
        return {"id": rid, "active_id": rid, "active_ids": [rid] if rid else [], "active_model": self.model, **self.context}

    def _eval_values(self):
        """What view expressions read: a relation as its id, an x2many as the list of its row ids."""
        return {n: (v.ids() if isinstance(v, LineSet) else v) for n, v in self.values.items()}

    def state(self, name, modifier):
        """True / False / None (unknown) for a modifier of a field on the values held now."""
        return meta.evaluate(self.fields[name].get(modifier), self._eval_values(), self._eval_context())

    def _line_state(self, table, key, vals, modifier):
        """A modifier of a table column on one row: the row's values, with `parent` the form (Form's O2MForm)."""
        info = self._sub(table).get(key) or {}
        values = self._eval_values() if modifier == "column_invisible" else vals
        return meta.evaluate(info.get(modifier), values, self._eval_context(), parent=self._eval_values())

    def snapshot(self):
        """Per field: value, the three modifiers now (None = unknown), and for a many2one the domain Odoo offers its choices from."""
        def value(name, v):
            return [{k: x for k, x in row["vals"].items()} for row in v.rows.values()] if isinstance(v, LineSet) else v
        return {n: {"value": value(n, self.values.get(n)), "invisible": self.state(n, "invisible"), "readonly": self.state(n, "readonly"),
                    "required": self.state(n, "required"),
                    **({"domain": self.domain_of(n)} if f.get("type") == "many2one" else {})} for n, f in self.fields.items()}

    def domain_of(self, name, scope=None, vals=None):
        """The domain the view or the field puts on a many2one, evaluated on the values held now; None when unknown."""
        text = (self._meta(scope).get(name) or {}).get("domain")
        if text in (None, False, ""):
            return []
        values = self._eval_values() if vals is None else vals
        value = meta.value_of(text, values, self._eval_context(), parent=self._eval_values() if scope else None) \
            if isinstance(text, str) else text
        return [list(t) if isinstance(t, tuple) else t for t in value] if isinstance(value, (list, tuple)) else None

    # -- onchange ----------------------------------------------------------------------------------------------------
    def _spec_of(self, info):
        if info.get("type") == "many2one":
            return {"fields": {"display_name": {}}}
        if info.get("type") in LISTS:
            sub = {n: self._spec_of(f) for n, f in self._sub_of(info).items()}
            return {"fields": sub} if sub else {}
        return {}

    @staticmethod
    def _sub_of(info):
        views = info.get("subviews") or {}
        return {f["name"]: f for f in (views.get("list") or views.get("form") or views.get("kanban") or {}).get("fields", [])}

    def _spec(self):
        return {n: self._spec_of(f) for n, f in self.fields.items()}

    def _wire(self, name):
        value = self.values[name]
        return value.commands() if isinstance(value, LineSet) else value

    def _onchange(self, name):
        """Form._perform_onchange: only the changed fields go in; what comes back is merged and marked as changed."""
        payload = {n: self._wire(n) for n in self.changed if n in self.values}
        args = [[self.record_id] if self.record_id else [], payload, [name] if name else [], self._spec()]
        answer = self.rpc.call(self.model, "onchange", args, {"context": self._ctx()}) or {}
        if answer.get("warning"):
            self.warnings.append(answer["warning"])
        for field, value in (answer.get("value") or {}).items():
            if field in self.fields:
                self.values[field] = self._plain(field, value, current=self.values.get(field))
                self.changed.add(field)
                self.moved.add(field)
        return answer

    # -- setting a value ---------------------------------------------------------------------------------------------
    def _resolve(self, name, value, out, scope=None, vals=None):
        """(True, plain value) or (False, None) when the simulation cannot follow what the script typed."""
        info = self._meta(scope).get(name) or {}
        kind = info.get("type")
        if kind in LISTS:
            return False, None
        if kind == "many2one":
            if isinstance(value, int) and not isinstance(value, bool):
                return True, value
            domain = self.domain_of(name, scope, vals) or []
            rows = self._search(info.get("relation"), str(value), domain)
            exact = [r for r in rows if _fold(r[1]) == _fold(value)]
            pick = exact[0] if len(exact) == 1 else rows[0] if len(rows) == 1 else None
            if pick is None:
                out += self._outside_domain(info, name, value, scope, domain) if not rows and domain else []
                return False, None
            self.names[self._name_key(info, name, pick[0], scope)] = pick[1]
            return True, pick[0]
        if kind == "selection":
            options = info.get("selection") or []
            key = next((k for k, label in options if _fold(value) in (_fold(k), _fold(label))), None)
            if key is None and options:
                out.append(finding("bad_selection", name, f"{value!r} is not a choice of {name}: "
                                   + ", ".join(f"{k}={label}" for k, label in options[:12]) + "."))
                return False, None
            return True, key if key is not None else value
        if kind == "boolean":
            return True, bool(value)
        if kind in ("date", "datetime") and isinstance(value, str):
            iso = self._iso(kind, value)
            if iso is None:
                out.append(finding("bad_date", name, f"{value!r} is not a {kind} in the user's format ({self._formats()[0]}"
                                   f"{' ' + self._formats()[1] if kind == 'datetime' else ''})."))
                return False, None
            return True, iso
        if kind in NUMBERS and isinstance(value, str):
            try:
                return True, float(value.replace(",", ""))
            except ValueError:
                return False, None
        return True, value.isoformat() if hasattr(value, "isoformat") else value

    def _formats(self):
        """The user's (date, time) display formats from res.lang; the en_US ones when Odoo does not say."""
        if not hasattr(self, "_lang_formats"):
            lang = (getattr(self.rpc, "user_context", None) or {}).get("lang") or "en_US"
            try:
                row = (self.rpc.call("res.lang", "search_read", [[["code", "=", lang]]], {"fields": ["date_format", "time_format"], "limit": 1}) or [{}])[0]
            except Exception:
                row = {}
            self._lang_formats = (row.get("date_format") or "%m/%d/%Y", row.get("time_format") or "%H:%M:%S")
        return self._lang_formats

    def _iso(self, kind, text):
        """A date or datetime typed the way the user's language shows it, as the ISO text Odoo's onchange takes. None when it does not parse."""
        date_format, time_format = self._formats()
        text = text.strip()
        if _ISO.match(text):
            return text
        patterns = [date_format] if kind == "date" else [f"{date_format} {time_format}", f"{date_format} %H:%M", date_format]
        for pattern in patterns:
            try:
                parsed = dt.datetime.strptime(text, pattern)
            except ValueError:
                continue
            return parsed.strftime("%Y-%m-%d") if kind == "date" else parsed.strftime("%Y-%m-%d %H:%M:%S")
        return None

    def _outside_domain(self, info, name, value, scope, domain):
        """The name matches one record only when the field's domain is left out: the choices the screen offers cannot show it."""
        loose = self._search(info.get("relation"), str(value), [])
        match = [r for r in loose if _fold(r[1]) == _fold(value)] or (loose if len(loose) == 1 else [])
        label = f"{scope}.{name}" if scope else name
        return [finding("not_selectable", label, f"{match[0][1]!r} exists but is not offered for {label} by its domain {domain!r} "
                        "on the values held now.", domain=domain)] if len(match) == 1 else []

    def _search(self, relation, text, domain):
        """name_search takes the domain as `args` up to Odoo 18 and as `domain` from Odoo 19; the server's major version decides
        the order, the other spelling is the fallback."""
        kwargs = {"name": text, "operator": "ilike", "limit": 8, "context": self._ctx()}
        order = ("domain", "args") if (getattr(self.rpc, "major", 0) or 0) >= 19 else ("args", "domain")
        try:
            return self.rpc.call(relation, "name_search", [], {**kwargs, order[0]: domain}) or []
        except Exception:
            return self.rpc.call(relation, "name_search", [], {**kwargs, order[1]: domain}) or []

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
        return out + self._warned(name, before)

    def _warned(self, name, before):
        return [finding("onchange_warning", name, f"onchange of {name} warned: {w.get('title', '')} {w.get('message', '')}".strip())
                for w in self.warnings[before:] if isinstance(w, dict)]

    def _not_selectable(self, name, record, scope=None, vals=None):
        """Form never checks it; the web client only offers records of the domain, so a chosen record outside it is a finding."""
        domain = self.domain_of(name, scope, vals)
        if domain is None:
            return []
        info = self._meta(scope).get(name) or {}
        try:
            count = self.rpc.call(info.get("relation"), "search_count",
                                  [domain + [["id", "=", record]]], {"context": self._ctx()})
        except Exception:
            return []
        if count == 0:
            label = f"{scope}.{name}" if scope else name
            display = self.names.get(self._name_key(info, name, record, scope), record)
            return [finding("not_selectable", label, f"{display!r} is not offered for {label} by its domain "
                            f"{domain!r} on the values held now.", domain=domain)]
        return []

    # -- table rows --------------------------------------------------------------------------------------------------
    def _row(self, table, values, base):
        """Findings for, and plain values of, the columns the script fills in one row (Form's O2MForm checks per column)."""
        out, vals = [], dict(base)
        for key, value in values.items():
            label = f"{table}.{key}"
            if key not in self._sub(table):
                out.append(finding("not_in_view", label, f"{key!r} is not a column of {table} in the form view of {self.model}."))
                continue
            for modifier, code in (("readonly", "set_readonly"), ("invisible", "set_hidden"), ("column_invisible", "set_hidden")):
                if self._line_state(table, key, vals, modifier) is True:
                    out.append(finding(code, label, f"{label!r} is {'read-only' if modifier == 'readonly' else 'hidden'} when the script "
                                       f"sets it: `{self._sub(table)[key].get(modifier)}`."))
            ok, plain = self._resolve(key, value, out, table, vals)
            if not ok:
                self.unresolved.add(label)
                continue
            self.unresolved.discard(label)
            vals[key] = plain
            if self._sub(table)[key].get("type") == "many2one" and plain:
                out += self._not_selectable(key, plain, table, vals)
        return out, {k: v for k, v in vals.items() if k in values and f"{table}.{k}" not in self.unresolved}

    def _table(self, table):
        if (self.fields.get(table) or {}).get("type") not in LISTS:
            return [finding("not_in_view", table, f"{table!r} is not a table of the form view of {self.model}.")]
        return [finding("set_readonly" if m == "readonly" else "set_hidden", table, f"{table!r} is {m} when the script edits it.")
                for m in ("readonly", "invisible") if self.state(table, m) is True]

    def add_line(self, table, values):
        """The script added a row (Form: O2MProxy.new, set the columns, save): the parent's onchange answers with the row's
        defaults and the totals."""
        bad = self._table(table)
        if bad and bad[0]["code"] == "not_in_view":
            return bad
        out, plain = self._row(table, values, {})
        before = len(self.warnings)
        if not isinstance(self.values.get(table), LineSet):
            self.values[table] = self._blank(table)
        fill_row(self, table, self.values[table].create({}), plain)
        self.changed.add(table)
        self.touched.add(table)
        self._onchange(table)
        return bad + out + self._warned(table, before)

    def set_line(self, table, index, values):
        """The script edited row `index` (0 = first) of a table."""
        bad = self._table(table)
        lines = self.values.get(table)
        if bad and bad[0]["code"] == "not_in_view":
            return bad
        if not isinstance(lines, LineSet) or not 0 <= index < len(lines):
            return [finding("no_such_line", table, f"{table!r} has {len(lines or [])} row(s) in the simulation; row {index} is not there.")]
        rid = lines.ids()[index]
        out, plain = self._row(table, values, lines.vals(rid))
        before = len(self.warnings)
        fill_row(self, table, rid, plain)
        self.changed.add(table)
        self.touched.add(table)
        self._onchange(table)
        return bad + out + self._warned(table, before)

    # -- checks ------------------------------------------------------------------------------------------------------
    def missing_required(self):
        """The web client validates field modifiers even inside a hidden page or group."""
        found = []
        for name, field in self.fields.items():
            value = self.values.get(name)
            if not isinstance(value, LineSet) and (field.get("type") == "boolean" or value not in (False, None, "")):
                continue
            hidden = "save_invisible" if "save_invisible" in field else "invisible"
            if self.state(name, hidden) is True or self.state(name, "column_invisible") is True:
                continue
            if isinstance(value, LineSet):
                found += self._missing_in_rows(name, value)
            elif self.state(name, "required") is True:
                found.append(finding("required_missing", name, f"{name!r} is required ({field.get('required')}) and empty at save.",
                                     expression=field.get("required")))
        return found

    def _missing_in_rows(self, table, lines):
        found = []
        for position, rid in enumerate(lines.ids()):
            vals = lines.vals(rid)
            for key, info in self._sub(table).items():
                if info.get("type") in (*LISTS, "boolean") or vals.get(key) not in (False, None, ""):
                    continue
                hidden = "save_invisible" if "save_invisible" in info else "invisible"
                if (self._line_state(table, key, vals, "required") is True and self._line_state(table, key, vals, hidden) is not True
                        and self._line_state(table, key, vals, "column_invisible") is not True):
                    found.append(finding("required_missing", f"{table}.{key}", f"Row {position + 1} of {table!r}: {key!r} is required "
                                         f"({info.get('required')}) and empty at save.", expression=info.get("required")))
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
        info = self.fields[name]
        kind, value = info.get("type"), self.values.get(name)
        if kind in LISTS or kind in ("date", "datetime", "binary", "html", "image"):
            return None
        if kind == "many2one":
            return self.names.get(self._name_key(info, name, value, None)) if value else ""
        if kind == "selection":
            return next((label for key, label in self.fields[name].get("selection") or [] if key == value), "" if not value else None)
        return value if value not in (False, None) or kind == "boolean" else ""

    @staticmethod
    def _same(name, want, text):
        return same_display(want, text)
