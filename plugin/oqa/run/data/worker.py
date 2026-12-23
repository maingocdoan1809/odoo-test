"""Runs inside `odoo shell`, on the Python of Odoo: creates the data of a case and takes it back. It imports nothing of oqa.

`serve(env, port, token)` answers one JSON line with one JSON line. Every record it makes gets an external id `__oqa__.<scope>__<id>_<n>` in the
same transaction, so whatever happens later the record can be found and removed. When the connection ends without `bye`, everything it loaded
is taken back at once.
"""
import collections
import datetime
import json
import socket
import traceback

MODULE = "__oqa__"
QUIET = {"tracking_disable": True, "mail_create_nolog": True, "mail_create_nosubscribe": True, "mail_notrack": True, "mail_auto_subscribe_no_notify": True,
         "no_reset_password": True}
PICK_AT_ONCE = 500
FORMATS = ("%Y-%m-%d %H:%M:%S", "%Y-%m-%d %H:%M", "%Y-%m-%d")


class Refused(Exception):
    """The data cannot be loaded, for a reason the user can act on."""


def zone(name):
    try:
        import pytz
        return pytz.timezone(name or "UTC")
    except ImportError:
        from zoneinfo import ZoneInfo
        return ZoneInfo(name or "UTC")


def to_utc(text, tz):
    """What the user would type for a date and time, as Odoo stores it."""
    for style in FORMATS:
        try:
            local = datetime.datetime.strptime(text, style)
        except ValueError:
            continue
        local = tz.localize(local) if hasattr(tz, "localize") else local.replace(tzinfo=tz)
        return local.astimezone(datetime.timezone.utc).replace(tzinfo=None)
    raise Refused(f"{text!r} is not a date and time: write 2026-12-23 09:00")


class Loading:
    """One `load`: the records made so far, and the existing ones already picked."""

    def __init__(self, env, user, tz):
        self.env, self.user, self.tz = env, user, tz
        self.made, self.named, self.used, self.pools = {}, {}, collections.defaultdict(set), {}

    def value(self, field, value, n):
        if isinstance(value, dict) and "record" in value:
            records = self.made[value["record"]]
            record = records[n] if len(records) > 1 and n < len(records) else records[:1]
            return record[value["field"]] if value.get("field") else record.id
        if isinstance(value, dict):
            return self.pick(value)
        if isinstance(value, list) and field.type in ("many2many", "one2many"):
            return [(6, 0, [self.value(field, item, n) for item in value])]
        if isinstance(value, str):
            value = value.replace("{n}", str(n))
            return to_utc(value, self.tz) if field.type == "datetime" and value else value
        return value

    def values(self, model, given, n):
        fields = self.env[model]._fields
        unknown = [name for name in given if name not in fields]
        if unknown:
            raise Refused(f"{model} has no field {', '.join(unknown)}")
        return {name: self.value(fields[name], value, n) for name, value in given.items()}

    def pick(self, spec):
        name = spec.get("as")
        if name in self.named:
            return self.named[name]
        model, field = spec["pick"], spec.get("field", "id")
        key = json.dumps([model, spec.get("domain", []), field, bool(spec.get("unique"))], sort_keys=True)
        pool = self.pools.get(key) or self.pools.setdefault(key, self.candidates(model, spec.get("domain", []), field, spec.get("unique")))
        value = next((v for v in pool if v not in self.used[model, field]), None)
        if value is None:
            raise Refused(f"not enough existing records of {model} for {spec.get('domain', [])}: {len(self.used[model, field])} used")
        self.used[model, field].add(value)
        if name:
            self.named[name] = value
        return value

    def candidates(self, model, domain, field, unique):
        """Values of `field` of the records the tested user can see, newest first."""
        seen, offset = self.env[model].with_user(self.user).with_context(active_test=not any(t[0] == "active" for t in domain if isinstance(t, list))), 0
        while True:
            records = seen.search(domain, order="id desc", limit=PICK_AT_ONCE, offset=offset)
            if not records:
                return
            values = [r[field] for r in records if r[field]]
            if unique and field != "id":
                rows = self.env[model].with_context(active_test=False).search_read([(field, "in", values)], [field])
                count = collections.Counter(row[field] for row in rows)
                values = [v for v in values if count[v] == 1]
            yield from values
            offset += PICK_AT_ONCE


class Data:
    def __init__(self, env, login):
        self.env = env(context={**env.context, **QUIET})
        self.user = self.env["res.users"].search([("login", "=", login)], limit=1)
        if not self.user:
            raise Refused(f"this database has no active user {login}")
        self.tz = self.user.tz or "UTC"
        self.old = {}                                                    # scope -> what `change` found

    def about(self):
        now = datetime.datetime.now(datetime.timezone.utc).astimezone(zone(self.tz))
        return {"db": self.env.cr.dbname, "uuid": self.env["ir.config_parameter"].sudo().get_param("database.uuid"), "tz": self.tz, "today": now.strftime("%Y-%m-%d")}

    def target(self, spec):
        records = self.env[spec["model"]].with_context(active_test=False).search(spec["domain"], limit=2)
        if len(records) != 1:
            raise Refused(f"data.change: {spec['domain']} finds {len(records) or 'no'} record{'s' if records else ''} of {spec['model']}, it must be exactly one")
        return records

    def peek(self, change):
        """The values `change` is going to replace. The caller keeps them on disk before anything is written."""
        rows = []
        for spec in change:
            record = self.target(spec)
            wrong = [f for f in spec["values"] if f not in record._fields or record._fields[f].type in ("one2many", "many2many", "binary")]
            if wrong:
                raise Refused(f"data.change cannot put back {spec['model']}.{', '.join(wrong)}")
            rows.append({"model": spec["model"], "id": record.id, "values": {k: v for k, v in record.read(list(spec["values"]), load=None)[0].items() if k != "id"}})
        return rows

    def load(self, scope, data):
        self.clean(scope)
        for spec in data.get("none", []):
            found = self.env[spec["model"]].search_count(spec["domain"])
            if found:
                raise Refused(f"{found} real record(s) of {spec['model']} are where this case measures, so its numbers would include them: {spec['domain']}")
        work = Loading(self.env, self.user, zone(self.tz))
        if data.get("change"):
            self.old[scope] = self.peek(data["change"])
        for spec in data.get("change", []):
            self.target(spec).write(work.values(spec["model"], spec["values"], 0))
        made = 0
        for spec in data.get("records", []):
            rows = spec.get("each") or [{}] * spec.get("count", 1)
            work.made[spec["id"]] = self.create(scope, spec["id"], spec["model"], [work.values(spec["model"], {**spec.get("values", {}), **row}, n) for n, row in enumerate(rows)])
            made += len(rows)
        for number, spec in enumerate(data.get("fill", []), 1):
            have, over = self.env[spec["model"]].search_count(spec["domain"]), spec.get("over", 0)
            pages = max(1, -(-(have - over) // spec["page"]))
            missing = pages * spec["page"] + over - have
            self.create(scope, f"fill{number}", spec["model"], [work.values(spec["model"], spec["values"], n) for n in range(missing)])
            made += missing
        return {"made": made}

    def create(self, scope, name, model, rows):
        records = self.env[model].create(rows)
        self.env["ir.model.data"].sudo()._update_xmlids(
            [{"xml_id": f"{MODULE}.{scope}__{name}_{n}", "record": record, "noupdate": True} for n, record in enumerate(records)])
        return records

    def restore(self, rows):
        for row in reversed(rows):
            self.env[row["model"]].browse(row["id"]).exists().write(row["values"])

    def names(self, scope=None):
        domain = [("module", "=", MODULE)] + ([("name", "=like", scope.replace("_", "\\_") + "\\_\\_%")] if scope else [])
        return self.env["ir.model.data"].sudo().search(domain, order="id desc")

    def clean(self, scope, changed=()):
        """Take back what `scope` made, the newest first. What other records hold on to is told, and tried again by the next run. `changed`: the
        old values when another process loaded it."""
        self.restore(self.old.pop(scope, changed))
        return {"left": self.remove(self.names(scope))}

    def remove(self, names):
        groups = []
        for name in names:
            if groups and groups[-1][0] == name.model:
                groups[-1][1].append(name.res_id)
            else:
                groups.append((name.model, [name.res_id]))
        left = []
        for model, ids in groups:
            records = self.env[model].with_context(active_test=False).browse(ids).exists() if model in self.env else ()
            if records and not self.unlinked(records):
                left += [f"{model} {record.id}" for record in records if not self.unlinked(record)]
        kept = {tuple(row.split(" ")) for row in left}
        names.exists().filtered(lambda n: (n.model, str(n.res_id)) not in kept).unlink()
        return left

    def unlinked(self, records):
        try:
            with self.env.cr.savepoint():
                records.unlink()
            return True
        except Exception:                                                # refused by a rule or a foreign key: whoever reads the reply is told which record
            self.env.invalidate_all()
            return False

    def sweep(self, keep):
        """What runs that ended badly left behind, except the scopes in `keep`."""
        names = self.names().filtered(lambda n: not any(n.name.startswith(scope + "__") for scope in keep))
        return {"found": len(names), "left": self.remove(names)}

    def has(self, scope):
        return bool(self.names(scope)[:1])


def answer(data, request):
    """Carry out one request in a transaction of its own."""
    cr = data.env.cr
    cr.rollback()                                                        # see what Odoo stored since the last request
    data.env.invalidate_all()
    name = request.pop("do")
    if name not in ("about", "peek", "load", "clean", "restore", "sweep", "has"):
        return {"error": f"unknown request {name}"}
    before = dict(data.old)
    try:
        result = getattr(data, name)(**request)
        data.env.flush_all()
        cr.commit()
        data.env.registry.signal_changes()                               # the running Odoo keeps system parameters in memory until it is told
        return {"ok": result}
    except Exception as error:
        cr.rollback()
        data.env.registry.reset_changes()
        data.old = before
        text = str(error) if isinstance(error, Refused) else "".join(traceback.format_exception_only(type(error), error)).strip()
        return {"error": text[-1500:]}


def serve(env, login, port, token):
    link = socket.create_connection(("127.0.0.1", port), timeout=30)
    link.settimeout(None)
    stream = link.makefile("rw", encoding="utf-8", newline="\n")

    def say(row):
        stream.write(json.dumps(row, ensure_ascii=False, default=str) + "\n")
        stream.flush()

    stream.write(token + "\n")
    try:
        data = Data(env, login)
    except Refused as error:
        return say({"error": str(error)})
    say(answer(data, {"do": "about"}))
    loaded = set()
    try:
        for line in stream:
            request = json.loads(line)
            if request["do"] == "bye":
                loaded.clear()
                return say({"ok": True})
            scope, kind = request.get("scope"), request["do"]
            if kind == "load":
                loaded.add(scope)
            say(answer(data, request))
            if kind == "clean":
                loaded.discard(scope)
    except OSError:                                                      # oqa was killed
        pass
    finally:
        for scope in loaded:
            answer(data, {"do": "clean", "scope": scope})
