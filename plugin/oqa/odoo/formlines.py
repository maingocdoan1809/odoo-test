"""The value of a one2many / many2many field in a simulated form: Odoo Form's X2MValue, O2MValue and M2MValue
(odoo/tests/form.py). Rows are kept by id; a row the script adds gets a `virtual_N` id; what was edited is remembered so that
`commands()` sends Odoo what the web client would: create, update (changed values only), link, delete or unlink."""
import itertools

SEQ = itertools.count()
VIRTUAL = "virtual_"


def virtual(rid):
    return isinstance(rid, str) and rid.startswith(VIRTUAL)


class LineSet:
    def __init__(self, rows=(), *, many2many=False):
        self.many2many = many2many
        self.rows = {}
        for row in rows:
            row = row if isinstance(row, dict) else {"id": row}
            self.rows[row["id"]] = {"vals": dict(row), "changed": set()}
        self.given = list(self.rows)

    def ids(self):
        return list(self.rows)

    def __len__(self):
        return len(self.rows)

    def vals(self, rid):
        return self.rows[rid]["vals"]

    def create(self, vals, rid=None):
        rid = rid if virtual(rid) and rid not in self.rows else f"{VIRTUAL}{next(SEQ)}"
        self.rows[rid] = {"vals": {**vals, "id": rid}, "changed": set(vals)}
        return rid

    def update(self, rid, vals):
        row = self.rows.get(rid)
        if row is not None:
            row["vals"].update(vals)
            row["changed"].update(vals)

    def apply(self, commands, plain=lambda name, value: value):
        """Merge Odoo's answer (Form._apply_onchange_): 0 create, 1 update, 2 delete, 3 unlink, 4 link, 5 clear, 6 set."""
        for cmd in commands:
            code = cmd[0]
            vals = {k: plain(k, v) for k, v in (cmd[2] if len(cmd) > 2 and isinstance(cmd[2], dict) else {}).items()}
            if code == 0:
                self.create(vals, cmd[1])
            elif code == 1:
                self.update(cmd[1], vals)
            elif code in (2, 3):
                self.rows.pop(cmd[1], None)
            elif code == 4:
                self.rows.setdefault(cmd[1], {"vals": {"id": cmd[1], **vals}, "changed": set()})
            elif code == 5:
                self.rows.clear()
            elif code == 6:
                self.rows = {rid: self.rows.get(rid) or {"vals": {"id": rid}, "changed": set()} for rid in cmd[2]}

    def commands(self, convert=lambda vals: vals):
        """O2MValue.to_commands / M2MValue.to_commands."""
        out = []
        for rid, row in self.rows.items():
            changed = {k: v for k, v in row["vals"].items() if k in row["changed"] and k != "id"}
            if virtual(rid):
                out.append([0, rid, convert(changed)])
                continue
            if rid not in self.given:
                out.append([4, rid, False])
            if row["changed"]:
                out.append([1, rid, convert(changed)])
        out += [[3 if self.many2many else 2, rid, False] for rid in self.given if rid not in self.rows]
        return out
