"""Loads and removes the data of cases over RPC, with the main account of the workspace. It works for an Odoo on any computer.

Every call is a transaction of its own, so a file on this computer (the ledger of a scope) says what was made and what was changed before the
next call is sent. When the account has no right to a model, the same requests go through a temporary server action (elevated.py). Records are made by `load`, the import of Odoo, which gives each its external id `__oqa__.<scope>__<id>_<n>` in the same
transaction: a record whose answer got lost is found by it. Only what this computer made is ever removed, because a test server is shared.
"""
import collections
import datetime
import itertools
import json
import re
import threading
from contextlib import suppress

from ... import workspace
from ...errors import OqaError
from ...odoo import RpcError
from . import elevated, verify
from .ledger import OLD, Ledger, amount
from .reuse import Reuse
from .values import LINKS, Values, from_utc, plain, table, zone

MODULE = "__oqa__"
QUIET = {"tracking_disable": True, "mail_create_nolog": True, "mail_create_nosubscribe": True, "mail_notrack": True, "mail_auto_subscribe_no_notify": True,
         "no_reset_password": True, "noupdate": True, "tz": "UTC"}
EVERY = {"active_test": False}
AT_ONCE = 500
SECONDS = 600
HIDE_MOST = 1000                                                         # real records hidden for one case; more means the range is too wide
MAIN = "admin"
EXPIRED = datetime.timedelta(days=1)                                  # nobody runs that long: whoever made it will not come back for it


def scope_name(sid, name) -> str:
    """The first part of the external ids: the session and what the data belongs to."""
    return re.sub(r"[^A-Za-z0-9]", "", sid) + "_" + re.sub(r"[^A-Za-z0-9]", "", name)


def chunks(rows):
    return (rows[start:start + AT_ONCE] for start in range(0, len(rows), AT_ONCE))


def like(scope):
    return ["name", "=like", (scope + "__").replace("_", "\\_") + "%"]


class Loader:
    """`keep`: scopes an earlier run left on purpose, for a screen the AI still works on."""

    def __init__(self, ws, env="main", profile=MAIN, keep=()):
        self.ws, self.env, self.profile, self.keep = ws, env, profile, set(keep)
        config = workspace.load(ws)
        target = workspace.env(config, env)
        self.url, self.db = target["url"], target["db"]
        self.prefix = config.get("test_prefix") or ""
        self.main = MAIN if MAIN in config["profiles"] else profile
        self.setup = self.viewer = None
        self.about, self.rights, self.children, self.guard = {}, {}, {}, threading.RLock()
        self.ledger, self.archived = Ledger(self.url, self.db), []
        self.work = {}                                                   # scope -> (what was asked, what had to be empty)

    def open(self):
        """Log in once. Raises OqaError with the reason."""
        with self.guard:
            if not self.setup:
                self.viewer = workspace.rpc(self.ws, self.env, self.profile)
                self.tz = zone(self.viewer.user_context.get("tz"))
                self.about = {"db": self.db, "tz": str(self.tz), "today": datetime.datetime.now(self.tz).strftime("%Y-%m-%d")}
                setup = self.viewer if self.main == self.profile else workspace.rpc(self.ws, self.env, self.main)
                setup.login_name = self.main
                self.setup = setup
                if self.ledger.action:
                    self._drop_action()
        return self

    def close(self):
        """The server action goes, the data stays as it is."""
        with self.guard:
            if isinstance(self.setup, elevated.Elevated):
                self.setup = self.setup.plain
                self._drop_action()

    def _drop_action(self):
        elevated.remove(self.setup, self.ledger.action)
        self.ledger.drop_action()

    # Requests

    def _ask(self, model, method, *args, context=None, **more):
        return self.setup.call(model, method, list(args), {**more, "context": {**self.setup.user_context, **(context or {})}})

    def _write(self, model, method, *args):
        return self.setup.call(model, method, list(args), {"context": {**self.setup.user_context, **QUIET}}, write=True, timeout=SECONDS)

    def _names(self, *domain):
        """The external ids of test data, the newest first. Nothing when the account may not read them: then the ledger has to do."""
        try:
            return self._ask("ir.model.data", "search_read", [["module", "=", MODULE], *domain], ["name", "model", "res_id"], order="id desc")
        except RpcError:
            return []

    def _allowed(self, model, operation) -> bool:
        if (model, operation) not in self.rights:
            self.rights[model, operation] = bool(self._ask(model, "check_access_rights", operation, raise_exception=False))
        return self.rights[model, operation]

    def _need(self, needs):
        """Go on with all rights when the account lacks one. Checked before anything is made: a record nobody can delete would stay on a server
        that others use."""
        missing = [f"{right} {model}" for model, right in dict.fromkeys(needs) if not self._allowed(model, right)]
        if missing and not isinstance(self.setup, elevated.Elevated):
            self.setup = elevated.Elevated(self.setup, ", ".join(missing).replace("unlink", "delete"), self.ledger.keep_action)

    # Data

    def load(self, scope, data, free=(), reuse=True) -> dict:
        """Make the database hold what `data` asks for, all of it or nothing: existing records that fit are used, missing ones created, and those
        too many hidden. `free`: for every entry of `records`, the fields that only are a label. `reuse`: not for a case that writes, it would
        write into real records."""
        with self.guard:
            self.open()
            left = self.unload(scope)
            if self.ledger.read(scope):
                raise OqaError(f"Odoo refused to delete what was loaded before: {', '.join(left[:5])}")
            self._need([(spec["model"], "read") for part in ("none", "change", "records", "fill") for spec in data.get(part, [])])
            work = Values(self.setup, self.viewer, self.tz)
            data = work.in_utc(data)
            entries = self._find(data, free, work, reuse)
            surplus = [self._surplus(spec, work) for spec in data.get("none", [])]
            self._need([(spec["model"], right) for spec, rows in entries if None in work.made[spec["id"]][1] for right in ("create", "write", "unlink")]
                       + [(spec["model"], right) for spec in data.get("fill", []) for right in ("create", "unlink")]
                       + [(spec["model"], "write") for spec in data.get("change", [])] + [(model, "write") for model, ids, _ in surplus if ids])
            work.setup = self.setup                                      # it may have all rights now
            ledger = {"changed": [], "made": []}
            self.ledger.write(scope, ledger)
            try:
                self._fill_in(scope, data, ledger, work, entries, surplus)
                ignored = data.get("may_differ", [])
                if wrong := [w for w in verify.records(self.setup, work.asked) if w["field"] not in ignored]:
                    raise OqaError("Odoo stored something else than the script asked for, so its own logic changed the test data: "
                                   + "; ".join(map(verify.text, wrong[:3])) + (f" and {len(wrong) - 3} more" if len(wrong) > 3 else ""))
                self.work[scope] = work, data.get("none", [])
            except OqaError:
                with suppress(OqaError):                                 # the reason it failed is told, the ledger stays for the next run
                    self.unload(scope)
                raise
            again = sum(map(len, work.again.values()))
            return {"made": amount({**ledger, "changed": []}) - again, "again": again, "reused": sum(map(len, work.reused.values())), "hidden": sum(len(ids) for _, ids, _ in surplus)}

    def _find(self, data, free, work, reuse):
        """[(entry of `records`, its rows)]. `work.made` gets the existing record of every row, or None for one to create."""
        look = Reuse(work, lambda model, ids: {row["res_id"] for row in self._names(["model", "=", model], ["res_id", "in", ids])})
        entries = []
        for number, spec in enumerate(data.get("records", [])):
            rows = [{**spec.get("values", {}), **row} for row in spec.get("each") or [{}] * spec.get("count", 1)]
            work.check(spec["model"], dict.fromkeys(name for row in rows for name in row))
            labels = {*(free[number] if number < len(free) else ()), *data.get("may_differ", [])}
            found, asked = look.match(spec, rows, labels) if reuse and spec.get("reuse", True) else ({}, {})
            missing = [n for n in range(len(rows)) if n not in found]
            again = look.again(spec["model"], rows, missing, self._idle(spec["model"], work), self.prefix) if missing else {}
            fit = look.in_order(spec["model"], len(rows), {**found, **again})
            work.made[spec["id"]] = spec["model"], [fit.get(n) if n in found else None for n in range(len(rows))]
            work.reused[spec["id"]] = sorted(record for n, record in found.items() if n in fit)
            work.again[spec["id"]] = {n: record for n, record in again.items() if n in fit}
            work.asked[spec["model"]].update({record: asked[record] for record in work.reused[spec["id"]]})
            entries.append((spec, rows))
        return entries

    def _idle(self, model, work):
        """Archived test records of this computer that no other entry of the script has taken."""
        busy = {record for spec_id, (other, _) in work.made.items() if other == model for record in work.again.get(spec_id, {}).values()}
        return {record: fields for record, fields in self.ledger.kept(model).items() if record not in busy}

    def _surplus(self, spec, work):
        """(model, the records in a range that must be empty, how to hide them)."""
        model, taken = spec["model"], work.taken[spec["model"]]
        ids = [record for record in self._ask(model, "search", spec["domain"], limit=HIDE_MOST + len(taken) + 1) if record not in taken]
        hide = spec.get("hide") or ({"active": False} if "active" in self.setup.fields(model) else None)
        if ids and (not hide or len(ids) > HIDE_MOST):
            many = f"more than {HIDE_MOST}" if len(ids) > HIDE_MOST else len(ids)
            raise OqaError(f"{many} real record(s) of {model} are where this case measures, so its numbers would include them: {spec['domain']}. "
                           + ("Narrow the domain to what the screen counts" if hide else 'Say in "hide" which values take a record out of the range'))
        work.check(model, hide or {})
        return model, ids, hide

    def _fill_in(self, scope, data, ledger, work, entries, surplus):
        rows = [self._peek(spec, work) for spec in data.get("change", [])]
        for model, ids, hide in surplus:
            rows += self._old(model, ids, work.row(model, hide, 0)) if ids else []
        ledger["changed"] = rows
        self.ledger.write(scope, ledger)                                 # the old values are safe before the first write
        if rows:
            self._keep_old(scope, ledger)
        for row in rows:
            for chunk in chunks(row["ids"]):
                self._write(row["model"], "write", chunk, row["given"])
            for record in row["ids"]:
                work.asked[row["model"]].setdefault(record, {}).update(row["given"])
        for spec, (model, ids, _) in zip(data.get("none", []), surplus):
            still = set(ids) & set(self._ask(model, "search", [*spec["domain"], ["id", "in", ids]])) if ids else ()
            if still:
                raise OqaError(f"{len(still)} record(s) of {model} are still in {spec['domain']} after they were hidden: \"hide\" must change a field the domain asks for")
        for spec, given in entries:
            ids = work.made[spec["id"]][1]
            mine = [n for n, record in enumerate(ids) if record is None or n in work.again[spec["id"]]]     # borrowed records stay as they are
            self._create(scope, spec["id"], spec["model"], given, work, ledger, ids, work.again[spec["id"]])
            if "after" in spec:
                self._write_after(spec, ids, mine, work)
        for number, spec in enumerate(data.get("fill", []), 1):
            work.check(spec["model"], spec["values"])
            have, over = self._ask(spec["model"], "search_count", spec["domain"]), spec.get("over", 0)
            pages = max(1, -(-(have - over) // spec["page"]))
            missing = [None] * (pages * spec["page"] + over - have)
            work.made[f"fill{number}"] = spec["model"], missing
            self._create(scope, f"fill{number}", spec["model"], [spec["values"]] * len(missing), work, ledger, missing)

    def _old(self, model, ids, given) -> list[dict]:
        """What `given` is going to replace: one row for all records that have the same values now."""
        names, groups = list(given), {}
        for chunk in chunks(ids):
            for row in self._ask(model, "read", chunk, names, load=None, context=EVERY):
                values = {name: row[name] for name in names}
                groups.setdefault(json.dumps(values, sort_keys=True, default=str), (values, []))[1].append(row["id"])
        return [{"model": model, "ids": group, "values": values, "given": given} for values, group in groups.values()]

    def _keep_old(self, scope, ledger):
        """The old values also go into the database, so that another computer can put them back if this one never returns."""
        entry = {"id": OLD, "model": "ir.config_parameter", "ids": []}
        with refusal():                                                  # without the right to it, only this computer can
            answer = self._write(entry["model"], "load", ["id", "key", "value"], [[f"{MODULE}.{scope}__{OLD}_0", f"oqa.old.{scope}", json.dumps(ledger["changed"], ensure_ascii=False)]])
            entry["ids"] = answer.get("ids") or []
            ledger["made"].append(entry)
            self.ledger.write(scope, ledger)

    def _peek(self, spec, work):
        """The one record to change, with the values it has now: `values` to write back, `before` to show."""
        model, names = spec["model"], list(spec["values"])
        ids = self._ask(model, "search", spec["domain"], limit=2, context=EVERY)
        if len(ids) != 1:
            raise OqaError(f"data.change: {spec['domain']} finds {len(ids) or 'no'} record{'s' if ids else ''} of {model}, it must be exactly one")
        fields = self.setup.fields(model)
        wrong = [f for f in names if f not in fields or fields[f]["type"] in ("one2many", "many2many", "binary")]
        if wrong:
            raise OqaError(f"data.change cannot put back {model}.{', '.join(wrong)}")
        work.check(model, spec["values"])
        row, = self._old(model, ids, work.row(model, spec["values"], 0))
        return {**row, "before": self._look(model, ids, names)[0]["values"]}

    def _create(self, scope, name, model, given, work, ledger, ids, again=None):
        """Create the records that `ids` has None for, and put them there. `again`: archived test records to write to instead."""
        again = again or {}
        rows = [(n, work.row(model, given[n], n)) for n, record in enumerate(ids) if record is None]
        entry = {"id": name, "model": model, "ids": [], "fields": sorted({name for _, row in rows for name in row})}
        ledger["made"].append(entry)
        if again:
            self._write_again(scope, entry, [(again[n], {"active": True, **values}) for n, values in rows if n in again], work, ledger)
            ids[:] = [again.get(n, record) for n, record in enumerate(ids)]
            rows = [row for row in rows if row[0] not in again]
        for _, alike in itertools.groupby(rows, key=lambda row: list(row[1])):              # a column left empty would replace the default of Odoo
            for chunk in chunks(list(alike)):
                columns, cells = table(self.setup.fields(model), [values for _, values in chunk])
                answer = self._write(model, "load", ["id", *columns], [[f"{MODULE}.{scope}__{name}_{n}", *line] for (n, _), line in zip(chunk, cells)])
                if not answer.get("ids") or len(answer["ids"]) != len(chunk):
                    raise OqaError(f"Odoo refused to create {model}: " + "; ".join(dict.fromkeys(str(m.get("message")) for m in answer.get("messages", [])[:3])))
                entry["ids"] += answer["ids"]
                for (n, values), record in zip(chunk, answer["ids"]):
                    ids[n] = record
                    work.asked[model][record] = values
                self.ledger.write(scope, ledger)

    def _write_after(self, spec, ids, mine, work):
        """Write the `after` fields of the records this load made: Odoo's create() had put its own values there."""
        groups = {}
        for n in mine:
            asked = work.asked[spec["model"]][ids[n]]
            values = {name: asked[name] for name in spec["after"] if name in asked}
            groups.setdefault(json.dumps(values, sort_keys=True), (values, []))[1].append(ids[n])
        for values, records in groups.values():
            for chunk in chunks(records) if values else ():
                self._write(spec["model"], "write", chunk, values)

    def _write_again(self, scope, entry, rows, work, ledger):
        """Give archived test records of this computer new values and a place in the scope, which archives them again in the end."""
        model = entry["model"]
        entry["ids"] += [record for record, _ in rows]
        self.ledger.write(scope, ledger)
        with refusal():                                                  # for another computer that has to clean up; without the right to it, only this one can
            self._write("ir.model.data", "load", ["module", "name", "model", "res_id", "noupdate"],
                        [[MODULE, f"{scope}__{entry['id']}_again{record}", model, str(record), "1"] for record, _ in rows])
        for chunk in chunks(rows):                                       # the import does not find a record that is archived
            self._write(model, "write", [record for record, _ in chunk], {"active": True})
        for _, alike in itertools.groupby(rows, key=lambda row: list(row[1])):
            for chunk in chunks(list(alike)):
                columns, cells = table(self.setup.fields(model), [values for _, values in chunk])
                answer = self._write(model, "load", [".id", *columns], [[str(record), *line] for (record, _), line in zip(chunk, cells)])
                if not answer.get("ids"):
                    raise OqaError(f"Odoo refused to write {model}: " + "; ".join(dict.fromkeys(str(m.get("message")) for m in answer.get("messages", [])[:3])))
                work.asked[model].update(chunk)
        fields = self.setup.fields(model)                                # the import of an existing record leaves a readonly field as it was
        for record, values in rows:
            if fixed := {name: value for name, value in values.items() if fields[name].get("readonly")}:
                self._write(model, "write", [record], fixed)

    # What is there

    def show(self, scope, data, sample) -> dict:
        """What Odoo has for `scope`, read back from the database: how many records of every entry, and the first ones as the user sees them."""
        with self.guard:
            work, _ = self.work[scope]
            changed = (self.ledger.read(scope) or {"changed": []})["changed"]
            fills = [{**spec, "id": f"fill{number}"} for number, spec in enumerate(data.get("fill", []), 1)]
            hidden = collections.Counter()
            for row in changed:
                if "before" not in row:
                    hidden[row["model"]] += len(row["ids"])
            return {"change": [{"count": 1, "stored": [{**self._look(row["model"], row["ids"], list(row["values"]))[0], "before": row["before"]}]} for row in changed if "before" in row],
                    "hidden": dict(hidden),
                    **{part: [self._made(work, spec, sample) for spec in specs] for part, specs in (("records", data.get("records", [])), ("fill", fills))}}

    def _made(self, work, spec, sample):
        names = list(dict.fromkeys([*spec.get("values", {}), *(name for row in spec.get("each", []) for name in row)]))
        model, ids = work.made[spec["id"]]
        there = self._ask(model, "search_count", [["id", "in", ids]], context=EVERY)
        seen = 0
        with refusal():
            seen = self.viewer.call(model, "search_count", [[["id", "in", ids]]], {"context": {**self.viewer.user_context, **EVERY}})
        return {"count": there, "seen": seen, "reused": len(work.reused.get(spec["id"], ())), "stored": self._look(model, ids[:sample], names) if ids else []}

    def _look(self, model, ids, names):
        fields = self.setup.fields(model)
        rows = self._ask(model, "read", ids, list(dict.fromkeys(["display_name", *names])), context=EVERY)
        return [{"id": row["id"], "name": row["display_name"], "values": {name: self._word(fields[name], row[name]) for name in names}} for row in rows]

    def _word(self, field, value):
        """A stored value in words: the name of a linked record, and times in the zone of the tested user."""
        kind = field["type"]
        if kind == "binary":
            return "(file)" if value else ""
        if kind in LINKS and value:
            linked = [value] if kind == "many2one" else [[r["id"], r["display_name"]] for r in self._ask(field["relation"], "read", value[:10], ["display_name"], context=EVERY)]
            return ", ".join(str(name) for _, name in linked)
        if kind == "datetime" and value:
            return from_utc(value, self.tz)
        return "" if value is False and kind != "boolean" else value

    def changes(self, scope) -> list[dict] | None:
        """What is no longer as it was loaded. None when another run loaded it, so this one does not know."""
        with self.guard:
            if scope not in self.work:
                return None
            work, empty = self.work[scope]
            return [*verify.records(self.setup, work.asked), *verify.borrowed(self.viewer, work.borrowed), *verify.intruders(self.setup, empty, work.asked)]

    def has(self, scope) -> bool:
        with self.guard:
            self.open()
            made = (self.ledger.read(scope) or {"made": []})["made"]
            return any(entry["ids"] and self._ask(entry["model"], "search_count", [["id", "in", entry["ids"][:1]]], context=EVERY) for entry in made)

    # Taking it back

    def unload(self, scope) -> list[str]:
        """Take it back. Returns the records Odoo refused to delete or to change back; they stay in the ledger, for the next try."""
        with self.guard:
            self.open()
            ledger = self.ledger.read(scope)
            self.work.pop(scope, None)
            if ledger is None:
                return []
            self._need([(entry["model"], "unlink") for entry in ledger["made"]] + [(row["model"], "write") for row in ledger["changed"]])
            stuck, told = [], []
            for row in reversed(ledger["changed"]):
                again, theirs = self._put_back(row)
                stuck += [{**row, "ids": again}] if again else []
                told += [f"{row['model']} {record}" for record in again] + [f"{row['model']} {record} (somebody else changed it meanwhile, so it stays)" for record in theirs]
            known = [(entry["model"], record) for entry in ledger["made"] for record in entry["ids"]]
            found = [(row["model"], row["res_id"]) for row in self._names(like(scope))]
            left, self.archived = [], []
            for model, group in itertools.groupby(dict.fromkeys([*found, *reversed(known)]), key=lambda pair: pair[0]):
                left += [(model, record) for record in self._remove(model, [record for _, record in group])]
            if left or stuck:
                self.ledger.write(scope, {"changed": stuck[::-1], "made": [{"id": "", "model": m, "ids": [r]} for m, r in reversed(left)]})
            else:
                self.ledger.forget(scope)
            if self.archived:
                self._remember(ledger)
            self._forget(scope, set(left))
            return told + [f"{model} {record}" for model, record in left] + [f"{model} {record} (Odoo never deletes this model, it is only archived)" for model, record in self.archived]

    def _remember(self, ledger):
        """The archived ones can serve the next case."""
        fields = {(entry["model"], record): entry.get("fields") for entry in ledger["made"] for record in entry["ids"]}
        for model, record in self.archived:
            if fields.get((model, record)):
                self.ledger.keep(model, {record: fields[model, record]})

    def _put_back(self, row) -> tuple[list[int], list[int]]:
        """(records to try again, records somebody else wrote after the test: their value stays)."""
        model, fields, again, theirs = row["model"], self.setup.fields(row["model"]), [], []
        for chunk in chunks(row["ids"]):
            with refusal() as answer:
                there = self._ask(model, "search", [["id", "in", chunk]], context=EVERY)
                writes = {}
                for now in self._ask(model, "read", there, list(row["values"]), load=None, context=EVERY) if there else []:
                    given = row.get("given", now)
                    ours = [name for name in row["values"] if verify.same(fields[name]["type"], given[name], now[name])]
                    writes.setdefault(tuple(ours), []).append(now["id"])
                    if any(name not in ours and not verify.same(fields[name]["type"], old, now[name]) for name, old in row["values"].items()):
                        theirs.append(now["id"])
                for ours, ids in writes.items():
                    if ours:
                        self._write(model, "write", ids, {name: row["values"][name] for name in ours})
            if answer:
                again += chunk
        return again, [record for record in theirs if record not in again]

    def _remove(self, model, ids) -> list[int]:
        """Delete the records, and return those Odoo refuses to delete."""
        left = []
        for chunk in chunks(ids):
            there = set(self._ask(model, "search", [["id", "in", chunk]], context=EVERY))
            used = self._used(model, sorted(there))
            left += [record for record in chunk if record in used] + self._unlink(model, [record for record in chunk if record in there - used])
        return left

    def _used(self, model, ids) -> set[int]:
        """Those that other people's records hang on: the database would delete these together with the test data."""
        used, ours = set(), [1, self.setup.uid, self.viewer.uid]
        if not ids:
            return used
        if model not in self.children:
            self.children[model] = []
            with refusal():
                self.children[model] = self._ask("ir.model.fields", "search_read", [["relation", "=", model], ["ttype", "=", "many2one"], ["store", "=", True], ["on_delete", "=", "cascade"]], ["model", "name"])
        for field in self.children[model]:
            with refusal():                                              # a wizard or a model without create_uid
                rows = self._ask(field["model"], "search_read", [[field["name"], "in", ids], ["create_uid", "not in", ours]], [field["name"]], context=EVERY)
                used |= {plain(row[field["name"]]) for row in rows}
        return used

    def _unlink(self, model, ids) -> list[int]:
        if not ids:
            return []
        with refusal() as answer:
            self._write(model, "unlink", ids)
        if not answer:
            return self._survivors(model, ids)
        half = len(ids) // 2
        return self._unlink(model, ids[:half]) + self._unlink(model, ids[half:]) if half else ids

    def _survivors(self, model, ids) -> list[int]:
        """Odoo said they are deleted, but the code of a project may only archive them. Those are told, and not tried again."""
        there = self._ask(model, "search", [["id", "in", ids]], context=EVERY)
        if not there or "active" not in self.setup.fields(model):
            return there
        hidden = {row["id"] for row in self._ask(model, "read", there, ["active"], context=EVERY) if not row["active"]}
        self.archived += [(model, record) for record in there if record in hidden]
        return [record for record in there if record not in hidden]

    def _forget(self, scope, left):
        """External ids of records that went together with another one."""
        gone = [row["id"] for row in self._names(like(scope)) if (row["model"], row["res_id"]) not in left]
        if gone:
            with suppress(RpcError):
                self._write("ir.model.data", "unlink", gone)

    def sweep(self) -> dict:
        """Take back what runs of this computer that ended badly left behind, except the scopes in `keep`. `others`: test records that another
        computer has in the database now. They are only touched when they are older than any run."""
        with self.guard:
            self.open()
            found, left = 0, []
            self._adopt()
            for scope in self.ledger.scopes():
                if scope not in self.keep:
                    ledger = self.ledger.read(scope) or {"changed": [], "made": []}
                    found += amount(ledger)
                    left += self.unload(scope)
            mine = tuple(scope + "__" for scope in self.ledger.scopes())
            return {"found": found, "left": left, "others": sum(not row["name"].startswith(mine) for row in self._names())}

    def _adopt(self):
        """Write down here what another computer made and never took back, so that it is taken back like our own."""
        before = (datetime.datetime.now(datetime.timezone.utc) - EXPIRED).strftime("%Y-%m-%d %H:%M:%S")
        known, scopes = self.ledger.scopes(), {}
        for row in reversed(self._names(["create_date", "<", before])):
            scope, _, name = row["name"].partition("__")
            if scope not in known:
                scopes.setdefault(scope, []).append({"id": name.rpartition("_")[0], "model": row["model"], "ids": [row["res_id"]]})
        for scope, made in scopes.items():
            old = [entry["ids"][0] for entry in made if entry["id"] == OLD]
            text = self._ask("ir.config_parameter", "search_read", [["id", "in", old]], ["value"]) if old else []
            self.ledger.write(scope, {"changed": json.loads(text[0]["value"]) if text else [], "made": made})


class refusal:
    """What Odoo said when it refused, as a list. An Odoo that does not answer is no refusal: that error goes on."""

    def __enter__(self):
        self.said = []
        return self.said

    def __exit__(self, kind, error, _):
        if kind and issubclass(kind, RpcError) and "Odoo refused" in str(error):
            self.said.append(str(error))
            return True
        return False
