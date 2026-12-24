"""Turns the `data` of a recipe into the records to create: looks up borrowed records, and writes values the way the import of Odoo reads them."""
import collections
import datetime
import json
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from ...errors import OqaError

PICK_AT_ONCE = 500
LINKS = ("many2one", "many2many", "one2many")
STORED = "%Y-%m-%d %H:%M:%S"
FORMATS = (STORED, "%Y-%m-%d %H:%M", "%Y-%m-%d")


def zone(name):
    if name in (None, "", False, "UTC"):
        return datetime.timezone.utc
    try:
        return ZoneInfo(name)
    except ZoneInfoNotFoundError as error:                               # Windows has no list of time zones of its own
        raise OqaError(f"This computer does not know the time zone {name}. Run: oqa init") from error


def to_utc(text, tz):
    """What the user would type for a date and time, as Odoo stores it."""
    for style in FORMATS:
        try:
            local = datetime.datetime.strptime(text, style)
        except ValueError:
            continue
        return local.replace(tzinfo=tz).astimezone(datetime.timezone.utc).strftime(STORED)
    raise OqaError(f"{text!r} is not a date and time: write 2026-12-23 09:00")


def from_utc(text, tz):
    return datetime.datetime.strptime(text, STORED).replace(tzinfo=datetime.timezone.utc).astimezone(tz).strftime(STORED)


def plain(value):
    """The id of a linked record, which Odoo reads as [id, name]."""
    return value[0] if isinstance(value, list) and len(value) == 2 and isinstance(value[1], str) else value


def cell(value) -> str:
    if value is None or value is False:
        return ""
    return "1" if value is True else ",".join(map(str, value)) if isinstance(value, list) else str(value)


def table(fields, rows):
    """(columns, cells) for `load`. Links go by database id."""
    names = list(rows[0])
    return [name + "/.id" if fields[name]["type"] in LINKS else name for name in names], [[cell(row[name]) for name in names] for row in rows]


class Values:
    """One set of data: the records made so far, and the existing ones already borrowed. `setup` prepares the data, `viewer` is the tested user."""

    def __init__(self, setup, viewer, tz):
        self.setup, self.viewer, self.tz = setup, viewer, tz
        self.made, self.named, self.used, self.pools = {}, {}, collections.defaultdict(set), {}
        self.taken = collections.defaultdict(set)                        # existing records that already play a part
        self.again = {}                                                  # entry of `records` -> {row number: archived test record to write to}
        self.reused = {}                                                 # entry of `records` -> the existing records it uses
        self.asked, self.borrowed = collections.defaultdict(dict), []     # to compare with later: {model: {id: values}}, and what was picked

    def in_utc(self, data):
        """The same data, with every date and time in a domain as Odoo stores it. The script writes all of them in the zone of the user."""
        def visit(value):
            if isinstance(value, list):
                return [visit(item) for item in value]
            if not isinstance(value, dict):
                return value
            model = value.get("pick") or value.get("model")
            return {key: self._domain(model, item) if key == "domain" else visit(item) for key, item in value.items()}
        return visit(data)

    def _domain(self, model, domain):
        def term(leaf):
            if not isinstance(leaf, list) or self._kind(model, leaf[0]) != "datetime":
                return leaf
            value = leaf[2]
            return [leaf[0], leaf[1], [to_utc(v, self.tz) for v in value] if isinstance(value, list) else to_utc(value, self.tz) if isinstance(value, str) else value]
        return [term(leaf) for leaf in domain]

    def _kind(self, model, path) -> str:
        """The type of a field of a domain, also through links: sla_id.start."""
        for name in path.split("."):
            field = self.setup.fields(model).get(name) if model else None
            if not field:
                return ""
            model = field.get("relation")
        return field["type"]

    def check(self, model, given):
        """Raises OqaError when the script names a field it may not set."""
        fields = self.setup.fields(model)
        unknown = [name for name in given if name not in fields]
        if unknown:
            raise OqaError(f"{model} has no field {', '.join(unknown)}, or {self.setup.login_name} may not see it")
        computed = [name for name in given if fields[name].get("depends") and fields[name].get("readonly")]
        if computed:                                                     # given the answer, a wrong computation would still PASS
            raise OqaError(f"Odoo computes {model}.{', '.join(computed)} itself, so test data may not set it. "
                           f"Set what it is computed from: {', '.join(sorted({d for name in computed for d in fields[name]['depends']}))}")

    def row(self, model, given, n):
        fields = self.setup.fields(model)
        return {name: self.resolved(fields[name]["type"], value, n) for name, value in given.items()}

    def is_new(self, value, n) -> bool:
        """Whether {"record": id} is a record that is still to be created."""
        ids = self.made[value["record"]][1]
        return (ids[n] if len(ids) > 1 and n < len(ids) else ids[0]) is None

    def claim(self, picks) -> bool:
        """An existing record has these values where the script borrows one: {field: (pick, value)}. Take them, if the pick allows every one."""
        for spec, value in picks.values():
            model, field, domain = spec["pick"], spec.get("field", "id"), spec.get("domain", [])
            if spec.get("as") in self.named:
                if self.named[spec["as"]] != value:
                    return False
                continue
            if not value or value in self.used[model, field] or not self.viewer.call(model, "search_count", [[*domain, [field, "=", value]]], {"context": self._seen(domain)}):
                return False
            if spec.get("unique") and self.setup.call(model, "search_count", [[[field, "=", value]]], {"context": {**self.setup.user_context, "active_test": False}}) != 1:
                return False
        for spec, value in picks.values():
            if spec.get("as") not in self.named:
                self._take(spec, value)
        return True

    def _take(self, spec, value):
        model, field = spec["pick"], spec.get("field", "id")
        self.used[model, field].add(value)
        self.borrowed.append((model, spec.get("domain", []), field, value))
        if spec.get("as"):
            self.named[spec["as"]] = value

    def _seen(self, domain):
        return {**self.viewer.user_context, "active_test": not any(t[0] == "active" for t in domain if isinstance(t, list))}

    def resolved(self, kind, value, n):
        if isinstance(value, dict):
            return self._record(value, n) if "record" in value else self._pick(value)
        if isinstance(value, list):
            return [self.resolved(kind, item, n) for item in value]
        if isinstance(value, str):
            value = value.replace("{n}", str(n))
            return to_utc(value, self.tz) if kind == "datetime" and value else value
        return value

    def _record(self, value, n):
        model, ids = self.made[value["record"]]
        record = ids[n] if len(ids) > 1 and n < len(ids) else ids[0]
        if not value.get("field"):
            return record
        return plain(self.setup.call(model, "read", [[record], [value["field"]]])[0][value["field"]])

    def _pick(self, spec):
        name = spec.get("as")
        if name in self.named:
            return self.named[name]
        model, field = spec["pick"], spec.get("field", "id")
        key = json.dumps([model, spec.get("domain", []), field, bool(spec.get("unique"))], sort_keys=True)
        pool = self.pools.get(key) or self.pools.setdefault(key, self._candidates(model, spec.get("domain", []), field, spec.get("unique")))
        value = next((v for v in pool if v not in self.used[model, field]), None)
        if value is None:
            raise OqaError(f"not enough existing records of {model} for {spec.get('domain', [])}: {len(self.used[model, field])} used")
        self._take(spec, value)
        return value

    def _candidates(self, model, domain, field, unique):
        """Values of `field` of the records the tested user can see, newest first."""
        context, offset = self._seen(domain), 0
        while rows := self.viewer.call(model, "search_read", [domain, [field]], {"order": "id desc", "limit": PICK_AT_ONCE, "offset": offset, "context": context}):
            values = [plain(row[field]) for row in rows if row[field]]
            if unique and field != "id":
                same = self.setup.call(model, "search_read", [[[field, "in", values]], [field]], {"context": {**self.setup.user_context, "active_test": False}})
                count = collections.Counter(plain(row[field]) for row in same)
                values = [v for v in values if count[v] == 1]
            yield from values
            offset += PICK_AT_ONCE
