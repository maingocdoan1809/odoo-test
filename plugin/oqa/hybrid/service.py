"""The browser owner executes at most one operation per request."""
from hashlib import sha256
import json

from ..runner import approved_plan
from ..runtime.client import error
from ..runtime.platform import directory
from .browser_ui import BrowserUI
from .journal import Blocked, Journal
from .runner import Runner, last, fence
from .schema import validate


def digest(recipe):
    validate(recipe["commands"], recipe["expected"])
    b = recipe["binding"]
    if not all(b.get(k) for k in ("db", "uid", "company", "profile", "ws", "env")):
        raise ValueError("Incomplete binding")
    if type(b["company"]) is not int or type(b["uid"]) is not int:
        raise ValueError("User and company must be integer identifiers")
    return sha256(json.dumps(recipe, sort_keys=True, allow_nan=False).encode()).hexdigest()


def journal(b):
    # Conservatively serialize all writes to the same DB/company, including other cases.
    return Journal(directory() / "hybrid", [b["db"].strip().casefold(), int(b["company"])])


def report(s, events, after=0):
    rows = []
    for n, e in enumerate(events, 1):
        if n <= after:
            continue
        data = e.get("state", e.get("token", {}))
        if data.get("attempt") != s["attempt"]:
            continue
        rows.append(dict(seq=n, event=e["event"], **{k: data.get(k) for k in
                         ("command", "revision", "trial", "status", "cursor", "generation")},
                         **{k: e[k] for k in ("before", "after", "completed", "reason", "response", "proof") if k in e}))
    effects = {row["command"]: row["result"]["effects"] for row in s["results"]
               if "effects" in row["result"]}
    effects.update(s.get("confirmed_effects", {}))
    if s["pending"]:
        effects[s["command"]] = "unknown"
    history = [e for e in events if e.get("state", e.get("token", {})).get("attempt") == s["attempt"]]
    dispatched = {e["state"]["command"] for e in history if e["event"] == "dispatch"}
    reason = None
    for e in reversed(history):
        state = e.get("state", {})
        if state.get("command") != s["command"]:
            continue
        if e.get("reason"):
            reason = e["reason"]
            break
        if e["event"] in {"missing-proof", "missing-output", "context-lost", "triage"}:
            reason = e["event"]
            break
        if e["event"] == "unresolved":
            reason = "unresolved"
    return {"reason": reason if s["status"] in {"FAIL", "BLOCKED", "UNKNOWN"} else None,
            "effects": effects, "token": fence(s), "repair_count": s["repairs"], "events": rows, "results": s["results"], "pending": s["pending"],
            "status": s["status"], "commands": s["commands"], "expected": s["expected"],
            "binding": s["binding"], "unexecuted": [c["id"] for c in s["commands"] if c["id"] not in dispatched]}


def handle(live, args, *, check_approval=approved_plan):
    try:
        recipe = args["recipe"]
        if args["approval"] != digest(recipe):
            raise Blocked("Approval does not match recipe")
        binding = recipe["binding"]
        if binding.get("sid") or binding.get("case"):
            approval, _ = check_approval(binding["sid"], binding["case"], live.ws, live.env, live.profile)
            if live.binding != (binding["sid"], binding["case"], approval) or binding.get("confirmed") != approval:
                raise Blocked("Studio approval changed")
        ui = BrowserUI(live)
        ui.context(recipe)
        runner = Runner(journal(binding), ui)
        action = args["action"]
        if action == "start":
            state = runner.start(recipe, args["attempt"], args.get("regression", False))
        else:
            token = args["token"]
            with runner.journal.locked() as log:
                state = runner.check(log, token)
                original = next(e["state"] for e in log.events if e["event"] == "start"
                                and e["state"]["attempt"] == state["attempt"])
                if any(original[k] != recipe[k] for k in ("commands", "expected", "binding")):
                    raise Blocked("Different approved case")
            if action == "advance":
                state = runner.advance(token)
            elif action == "patch":
                state = runner.patch(token, args.get("patch"))
            elif action == "resume":
                state = runner.resume(token)
            elif action == "stop":
                state = runner.stop(token)
            elif action != "events":
                raise Blocked("Unknown control")
        with runner.journal.locked() as log:
            result = report(state, log.events, args.get("after", 0))
        if state["status"] == "PAUSED":
            try:
                result["observation"] = ui.observe() if hasattr(ui, "observe") else {"location": ui.location(), "image": ui.proof()}
            except Exception:
                result["observation"] = {"unavailable": True}
        return {"ok": True, "exit_code": 0, "data": result}
    except (OSError, Blocked, KeyError, ValueError, TypeError, StopIteration) as exc:
        return error("BLOCKED", str(exc))
