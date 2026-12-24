"""Looks at the test data of many scripts against the database before anybody presses Run. It only reads."""
import json

from ... import workspace
from ...errors import OqaError
from ...odoo import RpcError
from ...recipe import moments
from .loader import MAIN
from .values import Values, zone

GONE = ("404", "doesn't exist", "does not exist", "KeyError")


class Preflight:
    def __init__(self, ws):
        profiles = workspace.load(ws)["profiles"]
        self.rpc = workspace.rpc(ws, profile=MAIN if MAIN in profiles else next(iter(profiles)))
        self.rpc.login_name = MAIN
        self.values, self.known = Values(self.rpc, self.rpc, zone(self.rpc.user_context.get("tz"))), {}

    def _once(self, key, look):
        """Hundred scripts ask the same: the answer is looked up once."""
        key = json.dumps(key, sort_keys=True, ensure_ascii=False)
        if key not in self.known:
            self.known[key] = look()
        return self.known[key]

    def _model(self, model):
        """(its fields, "") or (None, why not). A model the account may not read is left to the run, which can do more."""
        def look():
            try:
                return self.rpc.fields(model), ""
            except RpcError as error:
                return None, f"{model} is no model of this Odoo" if any(word in str(error) for word in GONE) else ""
        return self._once(["model", model], look)

    def _count(self, model, domain, every):
        def look():
            try:
                return self.rpc.call(model, "search_count", [domain], {"context": {**self.rpc.user_context, "active_test": not every}})
            except RpcError:
                return None
        return self._once(["count", model, domain, every], look)

    def screens(self, commands) -> list[str]:
        """Screens that `open` cannot open: they are missing, or the project draws them itself."""
        def look(xmlid):
            try:
                self.rpc.action(xmlid)
                return ""
            except RpcError as error:
                return str(error)
        return [f"command {c['id']}: {why}" for c in commands if c["op"] == "open" and (why := self._once(["open", c["args"]["action"]], lambda: look(c["args"]["action"])))]

    def problems(self, data, today) -> list[str]:
        data, found = moments.resolve({part: rows for part, rows in data.items() if part != "from"}, today), []
        for part in ("none", "change", "records", "fill"):
            for spec in data.get(part, []):
                fields, why = self._model(spec["model"])
                try:
                    spec = self.values.in_utc(spec)
                except RpcError:                                         # a model this account may not read: the run can
                    pass
                except OqaError as error:
                    found.append(f"data.{part}: {error}")
                if fields is None:
                    found += [f"data.{part}: {why}"] if why else []
                    continue
                rows = [spec.get("values", {}), *spec.get("each", []), spec.get("hide", {})]
                try:
                    self.values.check(spec["model"], dict.fromkeys(name for row in rows for name in row))
                except OqaError as error:
                    found.append(f"data.{part}: {error}")
                if part == "none" and "active" not in fields and not spec.get("hide"):
                    found.append(f"data.none: {spec['model']} has no field active. Say in \"hide\" which values take a real record out of the range")
                if part == "change" and (count := self._count(spec["model"], spec["domain"], True)) not in (1, None):
                    found.append(f"data.change: {spec['domain']} finds {count} records of {spec['model']}, it must be exactly one")
                found += [f"data.{part}: no record of {pick['pick']} matches {pick.get('domain', [])} for the account {self.rpc.login_name}, in its language"
                          for row in rows for pick in row.values() if isinstance(pick, dict) and "pick" in pick and self._model(pick["pick"])[0] is not None
                          and self._count(pick["pick"], pick.get("domain", []), any(t[0] == "active" for t in pick.get("domain", []) if isinstance(t, list))) == 0]
        return list(dict.fromkeys(found))
