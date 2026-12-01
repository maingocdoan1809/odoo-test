"""A single planner publishes each case's implementation into the approved execution queue."""
import time
from uuid import uuid4

from . import analysis, case_plan, claims, events, knowledge_flow, pgadmin, replay_targets, step_review
from .state import GateError
from .store import locked, read_json, write_json

LEASE_SECONDS = 300


def approved(session):
    strategy = read_json(session.dir / "strategy.json") or {}
    document = read_json(session.dir / "analysis.json")
    if not document or strategy.get("sha") != session.state().get("strategy_sha") or not analysis.verify_strategy(strategy, document):
        raise GateError("The approved strategy is missing or the case plan has changed.")
    return strategy, {case["id"]: case for case in document["cases"]}


def current(session, items):
    return {event["case"]: event["plan"] for event in events.read(session.dir)
            if event["kind"] == "operation_plan_ready" and event["case"] in items
            and event["analysis_sha"] == analysis.digest(items[event["case"]])}


def pending(session, order, ready):
    done = session.state()["results"]
    held = claims.table(session)
    return [case for case in order if case not in done and case not in ready and not held.get(case, {}).get("fresh")]


def assign(session, limit=None, priority=None):
    """Return a token only to the caller responsible for starting (or messaging) the planner. The planner gets the next 'limit' cases that have no plan, the
    ones the executors will need first when 'priority' (a list of case ids) is given."""
    with locked(_file(session)):
        lease = read_json(_file(session), {})
        if _active(lease):
            return None, []
        strategy, items = approved(session)
        cases = pending(session, strategy["order"], current(session, items))
        if priority:
            rank = {case: n for n, case in enumerate(priority)}
            cases = sorted(cases, key=lambda case: rank.get(case, len(rank)))
        if limit:
            cases = cases[:limit]
        if not cases:
            return None, []
        session.require("EXECUTE")
        token = uuid4().hex
        write_json(_file(session), {"token": token, "expires": time.time() + LEASE_SECONDS, "cases": cases, "step_reviews": True})
        return token, cases


def lease_of(session, *, include_expired=False):
    """The planner lease now in force ({token, expires, cases}), or None."""
    lease = read_json(_file(session), {})
    return lease if lease and (include_expired or _active(lease)) else None


def _file(session):
    return session.dir / "operation_planner.json"


def _active(lease):
    return bool(lease and lease["expires"] > time.time())


def expired(session):
    lease = read_json(_file(session), {})
    if not lease or _active(lease):
        return False
    state = session.state()
    if state["phase"] != "EXECUTE" or state.get("stopped") or state.get("waiting"):
        return False
    strategy, items = approved(session)
    return bool(pending(session, strategy["order"], current(session, items)))


def release(session, token):
    with locked(_file(session)):
        if read_json(_file(session), {}).get("token") == token:
            write_json(_file(session), {})


def cancel(session):
    with locked(_file(session)):
        if read_json(_file(session), {}):
            write_json(_file(session), {})


def with_operations(item, operations):
    return {**item, "steps": [{**step, "operation": operation}
                               for step, operation in zip(item["steps"], operations)]}


EXTRAS = ("group_hint", "needs_user", "start", "step_reviews", "coordination")


def _check_extras(plan):
    """What the planner adds beside the steps: how the case groups with others (screens, module, profile, difficulty) and what only a person can decide."""
    hint = plan.get("group_hint")
    if hint is not None:
        if (not isinstance(hint, dict) or not isinstance(hint.get("screens"), list) or not all(isinstance(s, str) for s in hint["screens"])
                or not isinstance(hint.get("difficulty", 1), int) or not 1 <= hint.get("difficulty", 1) <= 5):
            raise GateError('group_hint must be {"screens": [names], "module": text, "profile": text, "difficulty": 1-5, "shares_with": [case ids]}.')
    start = plan.get("start")
    if start is not None and not (replay_targets.is_action_xmlid(start) or isinstance(start, str) and start.startswith("/")):
        raise GateError("start needs a window action XML ID from the sitemap or a first-screen path.")
    asks = plan.get("needs_user")
    if asks is not None and (not isinstance(asks, list) or not all(isinstance(a, str) and a.strip() for a in asks)):
        raise GateError("needs_user is a list of questions.")


def _validate(item, plan):
    if not isinstance(plan, dict):
        raise GateError("Submit a JSON object for the operation plan.")
    _check_extras(plan)
    plan = {key: value for key, value in plan.items() if key not in EXTRAS}
    if set(plan) == {"operations"}:
        if any(pgadmin.is_database_step(step) for step in item["steps"]):
            raise GateError("Database verification needs a browser plan with PgAdmin evidence.")
        operations = plan["operations"]
        if not isinstance(operations, list) or len(operations) != len(item["steps"]):
            raise GateError("Supply exactly one catalog operation per approved step, in step order.")
        authored = [step.get("operation") for step in item["steps"]]
        if any(authored) and operations != authored:
            raise GateError("Reuse the explicitly approved catalog operations or supply a browser plan.")
        try:
            case_plan.validate(with_operations(item, operations)["steps"])
        except ValueError as error:
            raise GateError(str(error)) from error
    elif set(plan) == {"browser_steps", "reason"}:
        steps, reason = plan["browser_steps"], plan["reason"]
        if (not isinstance(steps, list) or len(steps) != len(item["steps"])
                or not all(isinstance(step, str) and step.strip() for step in steps)
                or not isinstance(reason, str) or not reason.strip()):
            raise GateError("A browser plan needs a reason and one concrete instruction per approved step, in step order.")
    else:
        raise GateError('Submit {"operations": [...]} or {"browser_steps": [...], "reason": "..."}.')


def submit(session, case, token, plan, picks=None):
    """Publish one case as an event so dispatch and the coordinator see the same plan."""
    with locked(_file(session)):
        session.require("EXECUTE")
        lease = read_json(_file(session), {})
        if not _active(lease) or lease["token"] != token:
            raise GateError("This planner no longer owns the queue. The coordinator must obtain a fresh brief.")
        strategy, items = approved(session)
        ready = current(session, items)
        if case in ready and ready[case] == plan:
            return
        remaining = pending(session, strategy["order"], ready)
        window = lease.get("cases") or remaining[:1]
        if case not in remaining or case not in window:
            raise GateError("Plan one of: " + (", ".join(c for c in window if c in remaining) or "none (you are finished)"))
        item = items[case]
        _validate(item, plan)
        if lease.get("step_reviews") or "step_reviews" in plan:
            source = next(c for c in session.cases()["cases"] if c["id"] == case)
            step_review.validate(plan, item, source)
        if picks is not None:
            if not isinstance(picks, list) or not all(isinstance(pick, str) for pick in picks):
                raise GateError("Knowledge picks must be a list of fact IDs.")
            knowledge_flow.pick(session, {case: picks})
        events.append(session.dir, "operation_plan_ready", case=case, plan=plan, analysis_sha=analysis.digest(item))
        write_json(_file(session), {**lease, "expires": time.time() + LEASE_SECONDS})
