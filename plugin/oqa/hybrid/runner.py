"""Checkpoint one approved operation at a time. The browser adapter owns all UI reads."""
from copy import deepcopy
from uuid import uuid4

from .schema import READ, OUTPUT, resolve, validate
from .journal import Blocked

FINAL = {"PASS", "FAIL", "STOPPED", "BLOCKED"}
FENCE = ("attempt", "owner", "generation", "revision", "cursor", "command", "trial", "status")


class LocatorError(ValueError):
    """A missing control can be repaired before any dispatch."""


def last(log):
    for event in reversed(log.events):
        if "state" in event:
            return deepcopy(event["state"])
    return None


def emit(log, state, event, **details):
    log.add({"event": event, "state": deepcopy(state), **details})
    return state


def current(s):
    cmd = deepcopy(s["commands"][s["cursor"]])
    cmd["args"] = resolve(cmd.get("args", {}), s["outputs"])
    if "record" in cmd:
        cmd["target"]["id"] = s["outputs"][cmd.pop("record")]
    # Expand the approved placeholder only in input data and the marker, never in assertions.
    if cmd["op"] == "set":
        cmd["args"]["values"] = {k: v.replace("{attempt}", s["attempt"]) if isinstance(v, str) else v
                                  for k, v in cmd["args"]["values"].items()}
    if cmd["op"] in ("autosave", "save") and cmd["target"].get("marker"):
        marker = cmd["target"]["marker"]
        post = cmd["target"].get("post", {})
        if post.get(marker["field"]) == marker["value"]:
            post[marker["field"]] = s["attempt"] + "." + cmd["id"]
        marker["value"] = s["attempt"] + "." + cmd["id"]
    return cmd


def fence(s):
    return {k: s[k] for k in FENCE}


class Runner:
    def __init__(self, journal, ui):
        self.journal, self.ui = journal, ui

    def start(self, recipe, attempt, regression=False):
        commands = validate(recipe["commands"], recipe["expected"])
        with self.journal.locked() as log:
            old = last(log)
            if old and (old["status"] not in FINAL or old["pending"]):
                raise Blocked("Previous attempt is active or has an unresolved effect")
            if not attempt or any(e.get("state", {}).get("attempt") == attempt for e in log.events):
                raise Blocked("Attempt already used")
            s = dict(attempt=attempt, owner=uuid4().hex, generation=1, cursor=0, revision=1,
                     commands=commands, expected=recipe["expected"], binding=recipe["binding"],
                     status="READY", command=commands[0]["id"], trial=0, repairs=0,
                     regression=regression, pending=False, outputs={}, results=[], retries=0,
                     instance=self.ui.instance)
            return emit(log, s, "start")

    @staticmethod
    def check(log, token):
        s = last(log)
        if not s or fence(s) != token:
            raise Blocked("Stale attempt, owner, revision or cursor")
        return s

    def pause(self, log, s, reason):
        s["status"] = "BLOCKED" if s["regression"] or s["repairs"] >= 2 else "PAUSED"
        return emit(log, s, "technical", reason=reason)

    def patch(self, token, change):
        with self.journal.locked() as log:
            s = self.check(log, token)
            if s["status"] != "PAUSED" or s["pending"] or s["regression"] or s["repairs"] >= 2:
                raise Blocked("Patch not permitted")
            s["repairs"] += 1
            emit(log, s, "proposal")
            try:
                if not isinstance(change, dict) or set(change) != {"locator"}:
                    raise ValueError("Only a locator can be proposed")
                locator = change["locator"]
                if not isinstance(locator, str) or not locator or len(locator) > 128:
                    raise ValueError("Invalid locator")
                cmd = current(s)
                cmd["locator"] = locator
                self.ui.verify(s, cmd)
            except Exception as exc:
                if s["repairs"] >= 2:
                    s["status"] = "BLOCKED"
                return emit(log, s, "rejected", reason=str(exc))
            original = s["commands"][s["cursor"]]
            before = original.get("locator")
            original["locator"] = locator
            s["revision"] += 1
            s["status"] = "READY"
            return emit(log, s, "patch", before=before, after=locator)

    def stop(self, token):
        with self.journal.locked() as log:
            return self.stop_locked(log, token)

    @staticmethod
    def stop_locked(log, token):
        s = last(log)
        if not s:
            raise Blocked("No matching attempt")
        current_token = fence(s)
        # A caller may still hold READY while this same command enters dispatch.
        ready_token = dict(current_token, status="READY", trial=s["trial"] - 1)
        if current_token != token and not (s["status"] in {"INTENT", "SENT"} and ready_token == token):
            raise Blocked("Stale attempt, owner, revision or cursor")
        if s["status"] in FINAL:
            raise Blocked("Already finished")
        s["status"] = "STOPPED"
        return emit(log, s, "stop")

    def resume(self, token):
        with self.journal.locked() as log:
            s = self.check(log, token)
            if s["status"] in FINAL and not s["pending"]:
                raise Blocked("Finished")
            s.update(generation=s["generation"] + 1, owner=uuid4().hex)
            cmd = current(s)
            emit(log, s, "transfer")
            if s["pending"]:
                try:
                    result = self.ui.reconcile(s, cmd)
                except Exception as exc:
                    log.add({"event": "reconcile-error", "token": fence(s), "reason": type(exc).__name__})
                    result = None
                if (not result or not result.get("proof") or result.get("effects") != 1
                        or type(result.get("value")) is not int or result["value"] <= 0):
                    s["status"] = "BLOCKED" if s["status"] != "STOPPED" else "STOPPED"
                    return emit(log, s, "unresolved")
                s["instance"] = self.ui.instance
                if s["status"] == "STOPPED":
                    s["pending"] = False
                    s.setdefault("confirmed_effects", {})[cmd["id"]] = 1
                    return emit(log, s, "stopped-reconciled", proof=result)
                return self.complete(log, s, cmd, result)
            try:
                restored = self.ui.restore(s, cmd)
            except Exception:
                restored = False
            if not restored:
                s["status"] = "BLOCKED"
                return emit(log, s, "context-lost")
            s["instance"] = self.ui.instance
            if s["status"] == "INTENT":
                return self.retry(log, s, "No dispatch started")
            if s["status"] == "SENT" and cmd["op"] in READ:
                s["status"] = "READY"
            return emit(log, s, "resumed")

    def retry(self, log, s, reason):
        s["retries"] += 1
        s["status"] = "READY" if s["retries"] <= 1 else "BLOCKED"
        return emit(log, s, "retry", reason=reason)

    def complete(self, log, s, cmd, result):
        point = cmd.get("point")
        op = cmd["op"]
        value = result.get("value")
        if point and (not result.get("proof") or result.get("actual") is None):
            s["status"] = "BLOCKED"
            return emit(log, s, "missing-proof", observed=result.get("actual"))
        if op in OUTPUT and not point:
            if ((op in ("autosave", "save") and (type(value) is not int or value <= 0))
                    or (op == "read" and not isinstance(value, str))):
                s["status"] = "BLOCKED"
                return emit(log, s, "missing-output")
            s["outputs"][cmd["id"]] = value
        s["pending"] = op == "save" and bool(point) and result.get("effects") not in (0, 1)
        if not s["pending"]:
            s.pop("baseline", None)
        failed = result.get("mismatch", False) or s["pending"]
        s["results"].append(dict(step=cmd["step"], command=cmd["id"], revision=s["revision"],
                                 point=point, expected=s["expected"].get(point), result=result))
        if failed:
            s["status"] = "FAIL" if point else "BLOCKED"
            return emit(log, s, "triage")
        s.update(cursor=s["cursor"] + 1, trial=0, repairs=0, retries=0)
        if s["cursor"] == len(s["commands"]):
            s.update(status="PASS", command=None)
        else:
            s.update(status="READY", command=s["commands"][s["cursor"]]["id"])
        return emit(log, s, "checkpoint", completed=cmd["id"])

    def advance(self, token):
        with self.journal.locked() as log:
            s = self.check(log, token)
            if s["status"] != "READY" or s["pending"]:
                raise Blocked("Not ready")
            cmd = current(s)
            s.update(status="INTENT", trial=s["trial"] + 1)
            emit(log, s, "intent")
            token = fence(s)
        with self.journal.locked() as log:
            s = self.check(log, token)
            try:
                control = self.ui.verify(s, cmd)
            except LocatorError as exc:
                return self.pause(log, s, str(exc))
            except Exception as exc:
                s["status"] = "BLOCKED"
                return emit(log, s, "wrong-context", reason=str(exc))
            if isinstance(control, dict) and "baseline" in control:
                s["baseline"] = control["baseline"]
            s.update(status="SENT", pending=cmd["op"] not in READ)
            emit(log, s, "dispatch")
            token = fence(s)
            dispatched = deepcopy(s)
        try:
            result = self.ui.perform(dispatched, cmd, control)
        except Exception as exc:
            result = {"error": type(exc).__name__}
        return self.accept(token, result)

    def accept(self, token, result):
        with self.journal.locked() as log:
            try:
                s = self.check(log, token)
            except Blocked:
                log.add({"event": "late", "token": token, "response": result})
                raise
            if s["status"] != "SENT":
                raise Blocked("Not dispatched")
            cmd = current(s)
            if cmd["op"] == "menu" and result.get("wrong_destination"):
                s.update(status="BLOCKED", pending=False)
                s.setdefault("confirmed_effects", {})[cmd["id"]] = 0
                return emit(log, s, "wrong-context", reason=result.get("reason", "Wrong destination model"), proof=result)
            if result.get("error"):
                if s["pending"]:
                    s["status"] = "UNKNOWN"
                    return emit(log, s, "inspect", reason=result["error"])
                if s["retries"] == 0:
                    return self.retry(log, s, result["error"])
                return self.pause(log, s, result["error"])
            return self.complete(log, s, cmd, result)

    def run(self, state):
        while state["status"] == "READY":
            state = self.advance(fence(state))
        return state
