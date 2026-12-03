"""Test data of one run: unique keys, existing records picked by condition, setup records created over RPC (setup only), relative dates, files.
Nothing here is ever a verdict: checks are `o.expect_*` on the screen."""
import datetime as dt
import re
import shutil
import time
from pathlib import Path

from .session import Blocked, ToolError


def _slug(text):
    return re.sub(r"[^A-Za-z0-9]+", "-", str(text)).strip("-")[:24] or "x"


class Data:
    def __init__(self, o, *, prefix="AUTO_TEST_", case="", run_id=None, files_dir=None, work_dir=None):
        self.o, self.prefix, self.case = o, prefix, case
        self.run_id = run_id or time.strftime("%m%d%H%M%S")
        self.files_dir = Path(files_dir) if files_dir else None
        self.work_dir = Path(work_dir) if work_dir else Path(".")
        self.refs = {}
        self._keys = {}
        self._lang = None
        o.data = self

    # ------------------------------------------------------------------ names
    def key(self, label):
        """A unique value for this run: AUTO_TEST_<label>_<case>_<run>. The same label gives the same value within the run."""
        if label not in self._keys:
            self._keys[label] = f"{self.prefix}{_slug(label)}_{_slug(self.case)}_{self.run_id}"
        return self._keys[label]

    # ------------------------------------------------------------------ reading existing data (read only)
    def pick(self, model, domain=None, field="display_name", index=0):
        """Display text of an existing record that matches `domain` (the first by id). Blocked when none exists."""
        rows = self.o.rpc.search_read(model, domain or [], [field], limit=index + 1, order="id")
        if len(rows) <= index:
            raise Blocked(f"No {model} record matches {domain or []}: the case needs one to exist.")
        val = rows[index][field]
        return val[1] if isinstance(val, list) and len(val) == 2 else val

    def count(self, model, domain=None):
        return self.o.rpc.call(model, "search_count", [domain or []])

    def ref(self, key):
        if key not in self.refs:
            raise ToolError(f"No setup record {key!r}: create it in o.setup() with data.create(..., key={key!r}).")
        return self.refs[key]

    # ------------------------------------------------------------------ setup writes
    def _guard(self, model, op):
        if not self.o.in_setup:
            raise ToolError(f"data.{op} on {model} outside o.setup(): what the testcase checks must be done on the screen.")
        if (model, op) in self.o.under_test or (model, "*") in self.o.under_test:
            raise ToolError(f"{op} on {model} is what this testcase checks: do it on the screen, not over RPC.")

    def create(self, model, key=None, **vals):
        self._guard(model, "create")
        rid = self.o.rpc.call(model, "create", [vals], write=True)
        rid = rid[0] if isinstance(rid, list) else rid
        if key:
            self.refs[key] = rid
        self.o.log["rpc_writes"].append({"op": "create", "model": model, "id": rid, "vals": {k: str(v)[:80] for k, v in vals.items()}})
        return rid

    def create_many(self, model, n, make):
        """n records from make(i) -> vals. Example: 81 records so a list has two pages."""
        self._guard(model, "create")
        vals = [make(i) for i in range(n)]
        ids = self.o.rpc.call(model, "create", [vals], write=True)
        self.o.log["rpc_writes"].append({"op": "create", "model": model, "count": n})
        return ids

    def write(self, model, ids, **vals):
        self._guard(model, "write")
        self.o.rpc.call(model, "write", [ids if isinstance(ids, list) else [ids], vals], write=True)
        self.o.log["rpc_writes"].append({"op": "write", "model": model, "ids": ids, "vals": {k: str(v)[:80] for k, v in vals.items()}})

    def call(self, model, method, ids, *args):
        self._guard(model, method)
        out = self.o.rpc.call(model, method, [ids if isinstance(ids, list) else [ids], *args], write=True)
        self.o.log["rpc_writes"].append({"op": method, "model": model, "ids": ids})
        return out

    # ------------------------------------------------------------------ dates
    def date(self, days=0, hours=None):
        """Today + days (in the user's timezone). With hours: a datetime at that hour."""
        today = dt.date.today() + dt.timedelta(days=days)
        return dt.datetime.combine(today, dt.time(hours, 0)) if hours is not None else today

    def _lang_formats(self):
        if self._lang is None:
            lang = (self.o.rpc.user_context or {}).get("lang") or "en_US"
            rows = self.o.rpc.search_read("res.lang", [["code", "=", lang]], ["date_format", "time_format"], limit=1)
            self._lang = rows[0] if rows else {"date_format": "%m/%d/%Y", "time_format": "%H:%M:%S"}
        return self._lang

    def format_date(self, value, with_time=False):
        f = self._lang_formats()
        fmt = f["date_format"] + (" " + f["time_format"] if with_time else "")
        if with_time and not isinstance(value, dt.datetime):
            value = dt.datetime.combine(value, dt.time(9, 0))
        return value.strftime(fmt)

    # ------------------------------------------------------------------ files
    def file(self, name, **replace):
        """A copy of a case file with tokens replaced (e.g. code=data.key('code')), so each run imports its own data."""
        if not self.files_dir or not (self.files_dir / name).is_file():
            raise Blocked(f"Case file {name!r} is missing (looked in {self.files_dir}).")
        src = self.files_dir / name
        dst = self.work_dir / f"{self.run_id}_{name}"
        if replace and src.suffix.lower() in (".csv", ".txt", ".json", ".xml"):
            text = src.read_text(encoding="utf-8-sig")
            for k, v in replace.items():
                text = text.replace("{" + k + "}", str(v))
            dst.write_text(text, encoding="utf-8")
        else:
            shutil.copyfile(src, dst)
        return dst
