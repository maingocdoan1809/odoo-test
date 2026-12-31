"""An Odoo that keeps records in memory and answers the calls the loader of test data makes, with the import and the access rights of Odoo."""
import threading

from fake_odoo import FakeOdoo
from oqa.run.data import elevated

TYPES = {"start": "datetime", "tags": "many2many", "parent": "many2one", "active": "boolean", "color": "char"}
NAMES = ("name", "start", "tags", "value", "key", "number", "parent", "active", "color")


class FakeDatabase(FakeOdoo):
    def __init__(self, rows, tz="Asia/Tokyo", **more):
        self.rows, self.next, self.tz = {"ir.model": {1: {"model": "res.partner"}}, **rows}, 100, tz
        self.elevated = False
        self.archives = set()                                            # models whose `unlink` only archives
        self.kept_by_import = set()                                      # readonly fields an import leaves alone on an existing record
        self.denied = set()                                              # (model, operation) the account has no right to
        self.logic = {}                                                  # model -> what the Python code behind `create` does to the values
        self.lose = 0                                                    # answers of `load` that never arrive, although the records are made
        self.guard = threading.Lock()
        super().__init__(**more)

    def session(self):
        return {**super().session(), "user_context": {"tz": self.tz}}

    def table(self, model):
        return self.rows.setdefault(model, {})

    def answer(self, params):
        kwargs = dict(params["kwargs"])
        self.context = kwargs.pop("context")
        with self.guard:
            self.elevated = False
            return getattr(self, params["method"])(params["model"], *params["args"], **kwargs)

    def fields_get(self, model, attributes=()):
        return {**{name: {"type": TYPES.get(name, "char"), "relation": "sla"} for name in NAMES},
                "write_uid": {"type": "many2one", "relation": "res.users"}, "lead": {"type": "char", "readonly": True}, "late": {"type": "boolean", "readonly": True, "depends": ["start"]}, "total": {"type": "float", "readonly": False, "depends": ["start"]}}

    def check_access_rights(self, model, operation, raise_exception=True):
        return (model, operation) not in self.denied

    @staticmethod
    def match(row, term):
        field, operator, value = term
        have = row.get(field, field == "active")
        if operator == "=like":
            return str(have).startswith(value.replace("\\_", "_").rstrip("%"))
        return {"=": have == value, "!=": have != value, "in": operator == "in" and have in value, "not in": operator == "not in" and have not in value,
                "<": operator == "<" and have and have < value, ">=": operator == ">=" and have and have >= value}[operator]

    def fits(self, row, domain):
        either = any if domain and domain[0] == "|" else all                                             # all the domains here are one or the other
        return either(self.match(row, t) for t in domain if t != "|")

    def search(self, model, domain, order="", limit=None, offset=0):
        if (model, "read") in self.denied and not self.elevated:
            raise ValueError(f"You are not allowed to access {model}")
        shown = not self.context.get("active_test", True) or any(t[0] == "active" for t in domain if t != "|")
        ids = sorted((i for i, row in self.table(model).items() if (shown or row.get("active", True)) and self.fits({**row, "id": i}, domain)), reverse="desc" in order)
        return ids[offset:][:limit]

    def search_count(self, model, domain):
        return len(self.search(model, domain))

    def create(self, model, values):
        if (model, "create") in self.denied:
            raise ValueError(f"You are not allowed to create {model}")
        return self.make(model, values)

    def run(self, model, ids):
        assert ids[0] in self.table(model)
        request = self.context["oqa_request"]
        assert request["method"] in elevated.METHODS
        self.elevated, self.context = True, request["context"]
        return {"oqa": getattr(self, request["method"])(request["model"], *request["args"], **request["kwargs"])}

    def search_read(self, model, domain, fields, **more):
        if model == "ir.model.data" and ["name", "=", "group_system"] in domain:
            return [{"id": 1, "model": "res.groups", "res_id": 3}]
        return self.read(model, self.search(model, domain, **more), fields)

    def read(self, model, ids, fields, load="_classic_read"):
        def one(i, name):
            value = self.table(model)[i].get(name, name == "active")
            if name == "display_name":
                return self.table(model)[i].get("name", f"{model},{i}")
            return [value, self.table("sla")[value]["name"]] if name == "parent" and value and load else value
        return [{"id": i, **{name: one(i, name) for name in fields}} for i in ids]

    def write(self, model, ids, values):
        for i in ids:
            self.table(model)[i].update(values)
        return True

    def unlink(self, model, ids):
        if (model, "unlink") in self.denied and not self.elevated:
            raise ValueError(f"You are not allowed to delete {model}")
        if model in self.archives:
            return self.write(model, ids, {"active": False})
        if any(self.table(model)[i].get("color") == "stuck" for i in ids):
            raise ValueError("still used by another record")
        for i in ids:
            del self.table(model)[i]
        for i in [i for i, row in self.table("ir.model.data").items() if row["model"] == model and row["res_id"] in ids]:
            del self.table("ir.model.data")[i]
        return True

    def make(self, model, values):
        self.next += 1
        self.table(model)[self.next] = values
        return self.next

    @staticmethod
    def read_cells(columns, cells):
        read = {"parent/.id": lambda c: int(c) if c else False, "active": bool}
        return {name.removesuffix("/.id"): read.get(name, lambda c: c or False)(c) for name, c in zip(columns, cells)}

    def load(self, model, columns, rows):
        if (model, "create") in self.denied and not self.elevated:
            raise ValueError(f"You are not allowed to create {model}")
        if any("explode" in row for row in rows):
            return {"ids": False, "messages": [{"type": "error", "message": "Odoo refused this record"}]}
        if columns[0] == ".id":
            missing = [record for record, *_ in rows if not self.table(model).get(int(record), {}).get("active", True)]
            if missing:                                                  # the import looks for the id with an ordinary search
                return {"ids": False, "messages": [{"type": "error", "message": f"Unknown database identifier {missing[0]}"}]}
            for record, *cells in rows:
                values = self.read_cells(columns[1:], cells)
                self.table(model)[int(record)].update({name: v for name, v in values.items() if name not in self.kept_by_import})
            return {"ids": [int(record) for record, *_ in rows], "messages": []}
        if model == "ir.model.data":
            return {"ids": [self.make(model, {**dict(zip(columns, row)), "res_id": int(row[3])}) for row in rows], "messages": []}
        ids = []
        for xid, *cells in rows:
            assert all(isinstance(c, str) for c in cells)                                               # the import reads text only
            values = self.read_cells(columns[1:], cells)
            ids.append(self.make(model, {"active": True, **values, **self.logic.get(model, {})}))
            module, name = xid.split(".", 1)
            self.make("ir.model.data", {"module": module, "name": name, "model": model, "res_id": ids[-1]})
        if self.lose:
            self.lose -= 1
            raise ValueError("the answer got lost")
        return {"ids": ids, "messages": []}
