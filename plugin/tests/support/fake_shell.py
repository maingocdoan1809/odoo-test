"""Stands in for `python odoo-bin shell`: runs the code it gets on stdin with an `env` over records in memory. What was committed is kept in the
file named by FAKE_ODOO_STORE, so a second shell finds what the first one left."""
import json
import os
import sys
from pathlib import Path
from types import SimpleNamespace

STORE = Path(os.environ["FAKE_ODOO_STORE"])
TYPES = {"start": "datetime", "tags": "many2many"}
START = {"rows": {}, "next": 100}


class Field:
    def __init__(self, name):
        self.type = TYPES.get(name, "char")


class Records:
    def __init__(self, env, model, ids=()):
        self.env, self._name, self.ids = env, model, list(ids)

    def __getitem__(self, key):
        if isinstance(key, str):
            return self.row.get(key, False)
        return Records(self.env, self._name, self.ids[key] if isinstance(key, slice) else [self.ids[key]])

    def __getattr__(self, name):
        if name in ("row", "ids", "env", "_name") or name.startswith("__"):
            raise AttributeError(name)
        return self.row.get(name, False)

    def __iter__(self):
        return (Records(self.env, self._name, [i]) for i in self.ids)

    def __len__(self):
        return len(self.ids)

    @property
    def id(self):
        return self.ids[0]

    @property
    def row(self):
        return self.table.get(str(self.ids[0]), {}) if self.ids else {}

    @property
    def table(self):
        return self.env.data["rows"].setdefault(self._name, {})

    @property
    def _fields(self):
        return {name: Field(name) for name in ("name", "start", "tags", "value", "key", "number", "parent", "active", "color")}

    def sudo(self):
        return self

    with_user = with_context = lambda self, *_, **__: self

    def _match(self, row, term):
        field, operator, value = term
        have = row.get(field, False)
        if operator == "=like":
            text = value.replace("\\_", "_")
            return str(have).startswith(text[:-1]) if text.endswith("%") else have == text
        return {"=": have == value, "!=": have != value, "in": operator == "in" and have in value}[operator]

    def search(self, domain, order="", limit=None, offset=0):
        ids = sorted((int(i) for i, row in self.table.items() if all(self._match({**row, "id": int(i)}, t) for t in domain)), reverse="desc" in order)
        return Records(self.env, self._name, ids[offset:][:limit])

    def search_count(self, domain):
        return len(self.search(domain))

    def search_read(self, domain, fields):
        return [{f: r[f] for f in fields} for r in self.search(domain)]

    def read(self, fields, load=None):
        return [{"id": self.id, **{f: self[f] for f in fields}}]

    def browse(self, ids):
        return Records(self.env, self._name, ids if isinstance(ids, list) else [ids])

    def exists(self):
        return Records(self.env, self._name, [i for i in self.ids if str(i) in self.table])

    def filtered(self, test):
        return Records(self.env, self._name, [r.id for r in self if test(r)])

    def create(self, rows):
        made = []
        for row in rows:
            if row.get("name") == "explode":
                raise ValueError("Odoo refused this record")
            self.env.data["next"] += 1
            made.append(self.env.data["next"])
            self.table[str(made[-1])] = {"active": True, **{k: str(v) if k == "start" else v for k, v in row.items()}}
        return Records(self.env, self._name, made)

    def write(self, values):
        for i in self.ids:
            self.table[str(i)].update(values)

    def unlink(self):
        if any(self.table[str(i)].get("color") == "stuck" for i in self.ids):
            raise ValueError("still used by another record")
        for i in self.ids:
            del self.table[str(i)]

    def _update_xmlids(self, rows):
        for row in rows:
            module, name = row["xml_id"].split(".", 1)
            self.create([{"module": module, "name": name, "model": row["record"]._name, "res_id": row["record"].id}])

    def get_param(self, key):
        return "uuid-1"


class Env:
    def __init__(self):
        self.context, self.data = {}, None
        self.registry = SimpleNamespace(signal_changes=lambda: None, reset_changes=lambda: None)
        self.cr = self
        self.dbname = sys.argv[sys.argv.index("-d") + 1]
        self.rollback()

    def __call__(self, context):
        self.context = context
        return self

    def __getitem__(self, model):
        return Records(self, model)

    def __contains__(self, model):
        return True

    def rollback(self):
        self.data = json.loads(STORE.read_text(encoding="utf-8")) if STORE.is_file() else json.loads(json.dumps(START))

    def commit(self):
        STORE.write_text(json.dumps(self.data, default=str), encoding="utf-8")

    invalidate_all = flush_all = lambda self: None

    def savepoint(self):
        return self

    def __enter__(self):
        self.saved = json.dumps(self.data, default=str)

    def __exit__(self, kind, *_):
        if kind:
            self.data = json.loads(self.saved)


if __name__ == "__main__":
    if "broken.conf" in " ".join(sys.argv):
        sys.exit("FATAL: database does not exist")
    exec(sys.stdin.read(), {"env": Env(), "__name__": "__main__"})
