import datetime as dt
import re
import shutil
import time
from pathlib import Path

from .. import paths
from .errors import FileNeeded, FixtureNeeded, ToolError, _num
from . import mailsim
from .proof import GLOBAL_MODELS
from .setup_values import check_values, refused


def _slug(text):
    return re.sub(r"[^A-Za-z0-9]+", "-", str(text)).strip("-")[:24] or "x"


def _cell(value):
    """CSV text into an Excel cell: keep real numbers numeric so Odoo imports them as numbers."""
    if not isinstance(value, str):
        return value
    text = value.strip()
    if re.fullmatch(r"[+-]?\d+", text):
        return int(text)
    if re.fullmatch(r"[+-]?\d*[.,]\d+", text) and text.count(",") + text.count(".") == 1:
        return float(text.replace(",", "."))
    return value


class Data:
    def __init__(self, o, *, prefix="AUTO_TEST_", case="", run_id=None, files_dir=None, work_dir=None, fixture_run=None, fixtures=None):
        self.o, self.prefix, self.case = o, prefix, case
        self.run_id = run_id or paths.run_id()
        self.fixture_run, self.fixtures = fixture_run, fixtures    # setup values and records kept across repair attempts
        self.stable = set()                                        # data.key labels that feed o.setup()
        self.files_dir = Path(files_dir) if files_dir else None
        self.work_dir = Path(work_dir) if work_dir else Path(".")
        self.refs = {}
        self.started = time.strftime("%Y-%m-%d %H:%M:%S", time.gmtime(time.time() - 2))   # UTC, as Odoo stores create_date
        self._created = {}
        self._generated = {}
        self._keys = {}
        self.shared_keys = {}
        self._lang = None
        o.data = self

    def prepare_script(self, source):
        from .fixtures import stable_labels

        self.stable = stable_labels(source)

    def run_data(self):
        return {
            "created": {model: len(ids) for model, ids in self._created.items() if ids},
            "run_keys": list(self._keys.values()),
        }

    def key(self, label):
        """A unique value for this run: AUTO_TEST_<label>_<case>_<run>. The same label gives the same value within the run."""
        if label not in self._keys:
            run = self.fixture_run if self.fixture_run and label in self.stable else self.run_id
            owner, run = self.shared_keys.get(label, (self.case, run))
            self._keys[label] = f"{self.prefix}{_slug(label)}_{_slug(owner)}_{run}"
        return self._keys[label]

    uniq = key

    def pick(self, model, domain=None, field="display_name", index=0, *, relation_id=False):
        """Read a matching field. Many2one values return their display text unless relation_id=True.
        relation_id=True without a field returns the matching record's id (for data.create values)."""
        rows = self.o.rpc.search_read(model, domain or [], [field], limit=index + 1, order="id")
        if len(rows) <= index:
            raise FixtureNeeded(self.o, model, domain or [])
        if relation_id and field == "display_name":
            return rows[index]["id"]
        val = rows[index][field]
        return val[0 if relation_id else 1] if isinstance(val, list) and len(val) == 2 and isinstance(val[1], str) else val

    def count(self, model, domain=None):
        return self.o.rpc.call(model, "search_count", [domain or []])

    def next_unique(self, model, field, *, start=1, domain=None, include_inactive=True):
        """Return max(field) + 1 across existing records (including inactive ones by default) for unique numeric fields."""
        ctx = {**getattr(self.o.rpc, "user_context", {}), "active_test": False} if include_inactive else getattr(self.o.rpc, "user_context", {})
        rows = self.o.rpc.call(model, "search_read", [domain or []],
                               {"fields": [field], "order": f"{field} desc", "limit": 1, "context": ctx})
        if not rows or rows[0].get(field) in (None, False, ""):
            return start
        try:
            return max(start, int(rows[0][field]) + 1)
        except (TypeError, ValueError):
            return start

    def ref(self, key):
        if key not in self.refs:
            raise ToolError(f"No setup record {key!r}: create it in o.setup() with data.create(..., key={key!r}).")
        return self.refs[key]

    def generated(self, model, key, field):
        """Allow UI edits of new records Odoo generated in a fixture's one2many."""
        parent = self.ref(key)
        self.require_created(model, [parent])
        rpc = self.o.rpc
        info = rpc.fields(model).get(field, {})
        child, inverse = info.get("relation"), info.get("relation_field")
        if info.get("type") != "one2many" or not child or not inverse:
            raise ToolError(f"{model}.{field} must be a one2many with a known inverse field.")
        roots = rpc.call(model, "read", [[parent]], {"fields": ["create_date"]})
        if not roots or not roots[0].get("create_date"):
            raise ToolError(f"Cannot verify when the {model} fixture was created.")
        domain = [(inverse, "=", parent), ("create_date", ">=", roots[0]["create_date"]), ("create_uid", "=", rpc.uid)]
        rows = rpc.search_read(child, domain, ["id"], limit=0)
        self._generated.setdefault(child, set()).update(row["id"] for row in rows)

    _READ_OPS = {"search", "search_read", "search_count", "read", "fields_get"}

    def _guard(self, model, op, ids=None):
        """Never refuses. A write is recorded with what makes it risky, so a person sees it next to the result:
        mid-step (not in o.setup()), on a model the testcase checks, not in the approved setup, or on a record this run did not create."""
        if op in self._READ_OPS:
            return
        notes = []
        if not self.o.in_setup or self.o.current is not None:
            notes.append("outside_setup")
        if (model, op) in self.o.under_test or (model, "*") in self.o.under_test:
            notes.append("on_tested_model")
        if self.o.setup_allowed is not None and (model, op) not in self.o.setup_allowed:
            notes.append("not_approved")
        if ids is not None and not self._created.get(model, set()).issuperset(ids):
            notes.append("existing_records")
        if model in GLOBAL_MODELS and not self.o.holds_exclusive():
            notes.append("global_unlocked")
        if notes:
            self.o.log.setdefault("write_notes", []).append({"model": model, "op": op, "notes": notes,
                                                             "step": (self.o.current or {}).get("n")})
        if getattr(self.o, "__dict__", {}).get("_strict_setup", False):
            blocked = set(notes) - {"global_unlocked"}
            if self.o.setup_allowed is None:
                blocked.add("not_approved")
            if blocked:
                raise ToolError(f"RPC {model}.{op} refused before sending: {', '.join(sorted(blocked))}.")

    def require_created(self, model, ids, *, allow_generated=False, ui=False):
        """Records of this run are the ones a script may change without a second look; any other is noted for the person who reads the result."""
        owned = self._created.get(model, set()) | (self._generated.get(model, set()) if allow_generated else set())
        if not owned.issuperset(ids):
            missing = [i for i in ids if i not in owned]
            if ui and self._made_by_this_run(model, missing):
                self._remember_created(model, missing)
            else:
                self.o.log.setdefault("write_notes", []).append({"model": model, "op": "change", "notes": ["existing_records"],
                                                                 "step": (self.o.current or {}).get("n")})

    def _made_by_this_run(self, model, ids):
        """A button or wizard of this run (Reverse, Create Invoice, ...) made the record as this profile after the run began:
        it is run data, not an existing record, whatever the screen that made it."""
        try:
            rows = self.o.rpc.search_read(model, [("id", "in", list(ids)), ("create_uid", "=", self.o.rpc.uid),
                                                  ("create_date", ">=", self.started)], ["id"])
        except Exception:
            return False
        return isinstance(rows, list) and len({r["id"] for r in rows}) == len(set(ids))

    def _remember_created(self, model, ids):
        self._created.setdefault(model, set()).update(ids)

    def create(self, model, key=None, **vals):
        self._guard(model, "create")
        if isinstance(key, dict):
            vals = {**key, **vals}
            key = None
        check_values(self.o.rpc, "create", model, vals)
        rid = self.fixtures.find(model, vals) if self.fixtures else None
        op = "reuse" if rid else "create"
        if not rid:
            rid = refused(lambda: self.o.rpc.call(model, "create", [vals], write=True), "create", model)
            rid = rid[0] if isinstance(rid, list) else rid
            if self.fixtures:
                self.fixtures.remember(model, vals, rid)
        self._remember_created(model, [rid])
        if key:
            self.refs[key] = rid
        self.o.log["rpc_writes"].append({"op": op, "model": model, "id": rid, "vals": {k: str(v)[:80] for k, v in vals.items()}})
        return rid

    def create_many(self, model, n, make):
        self._guard(model, "create")
        vals = [make(i) for i in range(n)]
        ids = self.o.rpc.call(model, "create", [vals], write=True)
        self._remember_created(model, ids if isinstance(ids, list) else [ids])
        self.o.log["rpc_writes"].append({"op": "create", "model": model, "count": n})
        return ids

    def write(self, model, ids, **vals):
        records = ids if isinstance(ids, list) else [ids]
        self._guard(model, "write", records)
        check_values(self.o.rpc, "write", model, vals)
        refused(lambda: self.o.rpc.call(model, "write", [records, vals], write=True), "write", model)
        self.o.log["rpc_writes"].append({"op": "write", "model": model, "ids": ids, "vals": {k: str(v)[:80] for k, v in vals.items()}})

    def call(self, model, method, ids, *args):
        records = ids if isinstance(ids, list) else [ids]
        self._guard(model, method, records)
        out = self.o.rpc.call(model, method, [records, *args], write=True)
        self.o.log["rpc_writes"].append({"op": method, "model": model, "ids": ids})
        return out

    def mail_in(self, *, subject, body, sender, to, model=None, reply_to=None, cc=None, attachments=None, key=None):
        """Receive an email as Odoo's mail gateway does (in o.setup()). `to` is an alias address of this database, e.g. the
        helpdesk alias; `model` names the record model when no alias routes it. `reply_to=<data.ref key>` with `model` makes it
        a reply on that record's thread. Returns the id of the record the mail landed on (also kept under `key`)."""
        self._guard("mail.thread", "message_process")
        rpc = self.o.rpc
        servers = mailsim.active_servers(rpc)
        if servers:
            self.o.log.setdefault("warnings", []).append(f"outgoing mail server active ({', '.join(servers)}): notifications of the incoming mail may be sent")
        self._mails = getattr(self, "_mails", 0) + 1
        in_reply = None
        if reply_to:
            if not model:
                raise ToolError("mail_in(reply_to=...) needs model= of that record.")
            last = rpc.search_read("mail.message", [["model", "=", model], ["res_id", "=", self.ref(reply_to)], ["message_id", "!=", False]],
                                   ["message_id"], limit=1, order="id desc")
            if not last:
                raise ToolError(f"{model} record {reply_to!r} has no message to reply to.")
            in_reply = last[0]["message_id"]
        msg = mailsim.build(subject=subject, body=body, sender=sender, to=to, cc=cc, in_reply_to=in_reply, attachments=attachments,
                            message_id=f"<{self.run_id}.{self._mails}.{_slug(self.case)}@oqa.test>")
        rid = rpc.call("mail.thread", "message_process", [model or False, msg.as_string()], write=True)
        self.o.log["rpc_writes"].append({"op": "message_process", "model": "mail.thread", "subject": subject[:80], "id": rid})
        if key and rid:
            self.refs[key] = rid
        return rid

    def date(self, days=0, hours=None):
        """Today + days (in the user's timezone). With hours: a datetime at that hour."""
        today = dt.date.today() + dt.timedelta(days=days)
        return dt.datetime.combine(today, dt.time(hours, 0)) if hours is not None else today

    def _lang_formats(self):
        if self._lang is None:
            lang = (self.o.rpc.user_context or {}).get("lang") or "en_US"
            rows = self.o.rpc.search_read("res.lang", [["code", "=", lang]],
                                          ["date_format", "time_format", "decimal_point", "thousands_sep"], limit=1)
            self._lang = rows[0] if rows else {"date_format": "%m/%d/%Y", "time_format": "%H:%M:%S"}
        return self._lang

    def _parse_number(self, text):
        f = self._lang_formats()
        return _num(text, f.get("decimal_point", "."), f.get("thousands_sep", ","), monetary=True)

    def _date_format(self, with_time):
        f = self._lang_formats()
        return f["date_format"] + (" " + f["time_format"] if with_time else "")

    def parse_date(self, value, with_time=False):
        if isinstance(value, dt.date):
            value = value.isoformat() if with_time else value.strftime("%Y-%m-%d")
        try:
            return dt.datetime.fromisoformat(value) if with_time else dt.date.fromisoformat(value)
        except ValueError:
            parsed = dt.datetime.strptime(value, self._date_format(with_time))
            return parsed if with_time else parsed.date()

    def format_date(self, value, with_time=False):
        value = self.parse_date(value, with_time) if isinstance(value, str) else value
        if with_time and not isinstance(value, dt.datetime):
            value = dt.datetime.combine(value, dt.time(9, 0))
        return value.strftime(self._date_format(with_time))

    def file(self, name, **replace):
        name = Path(name).name
        suffix = Path(name).suffix.lower()
        if suffix == ".xlsx" and ("text" in replace or "rows" in replace):
            return self._xlsx(name, replace.get("text"), replace.get("rows"))
        src = self.files_dir / name if self.files_dir else None
        if (not src or not src.is_file()) and name in {"fixture.docx", "fixture.csv"}:
            src = Path(__file__).with_name("fixtures") / name
        generated_docx = False
        if not src or not src.is_file():
            text = replace.pop("text", None)
            if text is not None and Path(name).suffix.lower() in {".csv", ".txt", ".json", ".xml"}:
                self.work_dir.mkdir(parents=True, exist_ok=True)
                dst = self.work_dir / f"{self.run_id}_{name}"
                dst.write_text(str(text), encoding="utf-8-sig")
                return dst
            if text is not None and Path(name).suffix.lower() == ".docx":
                src = Path(__file__).with_name("fixtures") / "fixture.docx"
                replace["text"] = text
                generated_docx = True
            else:
                raise FileNeeded(name, (".csv", ".txt", ".json", ".xml", ".xlsx", "DOCX via fixture.docx"))
        if generated_docx:
            dst = self.work_dir / "fixtures" / paths.run_id() / name
            dst.parent.mkdir(parents=True, exist_ok=True)
        else:
            dst = self.work_dir / f"{paths.run_id() if name in {'fixture.docx', 'fixture.csv'} else self.run_id}_{name}"
        if replace and src.suffix.lower() == ".docx":
            from xml.sax.saxutils import escape
            from zipfile import ZipFile

            with ZipFile(src) as template, ZipFile(dst, "w") as output:
                for part in template.namelist():
                    raw = template.read(part)
                    if part == "word/document.xml":
                        for key, value in replace.items():
                            raw = raw.replace(("{" + key + "}").encode(), escape(str(value)).encode())
                    output.writestr(part, raw)
        elif replace and src.suffix.lower() in (".csv", ".txt", ".json", ".xml"):
            text = src.read_text(encoding="utf-8-sig")
            for k, v in replace.items():
                text = text.replace("{" + k + "}", str(v))
            dst.write_text(text, encoding="utf-8")
        else:
            shutil.copyfile(src, dst)
        return dst

    def _xlsx(self, name, text, rows):
        """Write a real workbook: `rows=[...]` wins, otherwise `text` is parsed as CSV."""
        import csv
        import io

        from openpyxl import Workbook

        if rows is None:
            rows = [[_cell(value) for value in row]
                    for row in csv.reader(io.StringIO(str(text or "").lstrip("\ufeff"))) if row]
        book = Workbook()
        sheet = book.active
        sheet.title = "Sheet1"
        for row in rows:
            sheet.append(row)
        self.work_dir.mkdir(parents=True, exist_ok=True)
        dst = self.work_dir / f"{self.run_id}_{name}"
        book.save(dst)
        return dst
