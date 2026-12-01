"""Run approved operations with a shared browser and normal session evidence."""

import json
import re
from time import perf_counter
from urllib.parse import urljoin
from uuid import uuid4

from . import analysis, browser, captions, case_plan, claims, connect, events, evidence, fixtures, live, operation_plans, pgadmin, record_names, replays, workspace
from .case_operations import CaseOperations, MissingPrecondition, UnexpectedOutcome
from .secrets import default_store
from .state import GateError


def _execution_items(items, plans):
    resolved = dict(items)
    for case, plan in plans.items():
        item = items[case]
        if "operations" in plan:
            resolved[case] = operation_plans.with_operations(item, plan["operations"])
        else:
            resolved[case] = {**item, "steps": [{key: value for key, value in step.items() if key != "operation"}
                                                for step in item["steps"]]}
    return resolved

def _ready_plan(item):
    steps = item["steps"]
    if not case_plan.present(steps) or any(pgadmin.is_database_step(step) for step in steps):
        return False
    # These cases need the worker's database workflow and its supplemental evidence.
    evidence_text = " ".join(f"{s['action']} {s.get('evidence', '')}" for s in steps)
    return not re.search(r"\bpgadmin\b|database|cơ sở dữ liệu|\bcsdl\b", evidence_text, re.I)


def dispatchable(session, case, item, plan):
    """Choose catalog execution when a submitted plan can run without the live worker."""
    if "operations" not in plan or not _ready_plan(operation_plans.with_operations(item, plan["operations"])):
        return False
    for event in reversed(events.read(session.dir)):
        if event.get("case") == case and event["kind"] in ("executor_exited", "attempt_finished"):
            return event["kind"] == "attempt_finished" and event["status"] == "STOPPED"
    return True


def _login(page, config, profile):
    def session_info():
        response = page.request.post(urljoin(config["url"], "/web/session/get_session_info"),
                                     data={"jsonrpc": "2.0", "params": {}})
        try:
            return response.json().get("result") or {}
        except ValueError:
            return {}

    info = session_info()
    if not info.get("uid"):
        connect.reach(page, config, profile, default_store(), urljoin(config["url"], "/web"))
        info = session_info()
    if (not info.get("uid") or (config.get("db") and info.get("db") != config["db"])
            or info.get("username") != profile["login"]):
        raise GateError("The browser session does not match the configured database and profile.")


def _picture(session, case, attempt, step, operations, language, total, status):
    target = operations.target
    target.scroll_into_view_if_needed()
    box = target.bounding_box()
    if not box or box["width"] <= 0 or box["height"] <= 0:
        raise GateError("The operation did not leave a visible evidence target.")
    folder = session.dir / "evidence" / re.sub(r"[^\w.-]+", "_", case) / f"a{attempt}"
    folder.mkdir(parents=True, exist_ok=True)
    raw = folder / f"s{step['n']}_raw.png"
    annotated = folder / f"s{step['n']}_annotated.png"
    operations.page.screenshot(path=str(raw))
    rect = tuple(max(0, round(box[key])) for key in ("x", "y", "width", "height"))
    label = captions.text(step, language, total=total, status=status)
    evidence.annotate(raw, [rect], label, annotated, ok=status == "PASS")
    return {"raw": raw.relative_to(session.dir).as_posix(),
            "annotated": annotated.relative_to(session.dir).as_posix(),
            "caption": label, "target": step["operation"]["name"], "box": rect}


def _operations(session, case, page, config, fixture_key, timeout):
    from .worker_mcp import _reference

    return CaseOperations(page, config["url"], fixture_key, timeout=timeout,
                          reference=lambda name: _reference(session, case, name))


def _case(session, item, page, config):
    ident, steps = item["id"], item["steps"]
    operations = _operations(session, ident, page, config, lambda label: fixtures.run_key(session, ident, label),
                             1000 * item.get("timeout_s", 8))
    attempt = session.begin_attempt(ident)
    events.append(session.dir, "case_started", case=ident, attempt=attempt, runner="planned")
    start = perf_counter()

    def record(step, action):
        session.require("EXECUTE")
        try:
            observed = action()
        except UnexpectedOutcome as error:
            save_step(step, "FAIL", str(error))
            raise
        save_step(step, "PASS", json.dumps(observed, ensure_ascii=False, sort_keys=True))
        return observed

    def save_step(step, status, actual):
        session.require("EXECUTE")
        picture = _picture(session, ident, attempt, step, operations, config["evidence_language"], len(steps), status)
        events.append(session.dir, "step", case=ident, attempt=attempt, n=step["n"], status=status,
                      caption=step["action"], expected=step["expected"], actual=actual, images=[picture], checks=1)

    reason, category = "", ""
    try:
        case_plan.execute(steps, operations.handlers(), record)
        status = "PASS"
    except Exception as error:
        # Stop owns the result if it already closed this attempt.
        session.require("EXECUTE")
        reason = str(error).splitlines()[0] or type(error).__name__
        if isinstance(error, UnexpectedOutcome):
            status, category = "FAIL", "application"
        else:
            status, category = "BLOCKED", "precondition" if isinstance(error, MissingPrecondition) else "automation"
            events.append(session.dir, "diagnosis", case=ident, attempt=attempt, category=category, detail=reason)
    recorded = live._recorded(session, ident, attempt)
    elapsed = round(perf_counter() - start, 3)
    failed = next((n for n, step in recorded.items() if step["status"] == "FAIL"), None)
    basis = analysis._basis(steps[failed - 1]) if failed else ""
    if basis:
        reason = f"{reason} [{basis}]"
    session.require("EXECUTE")
    for step in steps:
        if step["n"] not in recorded:
            events.append(session.dir, "step", case=ident, attempt=attempt, n=step["n"], status="SKIPPED",
                          caption=step["action"], expected=step["expected"], actual="not run", images=[], checks=0)
    events.append(session.dir, "attempt_finished", case=ident, attempt=attempt, status=status, reason=reason,
                  category=category, failed_step=failed, runner="planned", duration_s=elapsed,
                  **({"basis": basis} if basis else {}))
    session.finish_case(ident, status, reason, category, basis)
    return {"case": ident, "status": status, "steps_checked": len(recorded), "elapsed_s": elapsed, "reason": reason}


def run(session, cases=None, *, agent=None):
    """Run the selected ready plans, consuming at most one browser slot."""
    session.require("EXECUTE")
    strategy, items = operation_plans.approved(session)
    plans = operation_plans.current(session, items)
    items = _execution_items(items, plans)
    if agent:
        if not cases or len(cases) != 1 or cases[0] not in plans:
            raise GateError("An executor runs only its own submitted operation plan.")
        claims.require_owner(session, cases[0], agent)
    if cases and set(cases) - set(strategy["order"]):
        raise GateError("Requested cases must be in the approved strategy.")
    requested = [case for case in strategy["order"] if cases is None or case in cases]
    selected = [case for case in requested if _ready_plan(items[case])]
    unused = [case for case in requested if case not in selected]
    for case in selected:
        case_plan.validate(items[case]["steps"])
    if not selected or (not agent and not set(selected) & set(claims.free_cases(session))):
        return {"runs": [], "not_supported": unused, "waiting": selected, "browser_launches": 0}
    config = workspace.load(session.ws)
    profiles = {profile["name"]: profile for profile in config["profiles"]}
    states, results = {}, []
    owner = agent or "planned-" + uuid4().hex[:8]
    with browser.launch() as new_page:
        for ident in selected:
            if session.state()["phase"] != "EXECUTE":
                break
            session.require("EXECUTE")
            operation_plans.approved(session)
            if live._open_attempt(session, ident):
                continue
            if agent:
                claims.require_owner(session, ident, agent)
            else:
                claimed, _ = claims.claim(session, owner, ident)
                if not claimed:
                    continue
            profile = items[ident]["profile"]
            context = None
            try:
                auth = states.get(profile) or connect.storage_path(session, profile)
                context, page = new_page(auth)
                try:
                    _login(page, config, profiles[profile])
                except (connect.LoginFailed, GateError) as error:
                    reason = str(error)
                    session.declare(ident, "BLOCKED", reason, "precondition")
                    results.append({"case": ident, "status": "BLOCKED", "steps_checked": 0,
                                    "elapsed_s": 0, "reason": reason})
                else:
                    results.append(_case(session, items[ident], page, config))
                    states[profile] = context.storage_state()
            finally:
                if context is not None:
                    context.close()
                if not agent:
                    claims.release(session, ident, missing_ok=True, agent=owner)
    finished = {row["case"] for row in results}
    return {"runs": results, "not_supported": unused,
            "waiting": [case for case in selected if case not in finished], "browser_launches": 1}


def replay(session, cases=None, env=None):
    """Replay plans that passed live, keeping their original live results and pictures."""
    state = session.require("EXECUTE", "REPORT", "DONE")
    strategy, items = operation_plans.approved(session)
    items = _execution_items(items, operation_plans.current(session, items))
    if cases and set(cases) - set(strategy["order"]):
        raise GateError("Requested cases must be in the approved strategy.")
    proved = {event["case"] for event in events.read(session.dir)
              if event["kind"] == "attempt_finished" and event.get("runner") == "planned" and event["status"] == "PASS"}
    requested = [case for case in strategy["order"] if cases is None or case in cases]
    selected = [case for case in requested if case in proved and
                state["results"].get(case, {}).get("status") == "PASS" and _ready_plan(items[case])]
    config = workspace.for_env(workspace.load(session.ws), env)
    for case in selected:
        case_plan.validate(items[case]["steps"])
    result = {"runs": [], "not_supported": [case for case in requested if case not in selected],
              "waiting": [], "browser_launches": 0}
    if not selected:
        return result
    profiles = {profile["name"]: profile for profile in config["profiles"]}
    auth = {}
    result["browser_launches"] = 1
    with browser.launch() as new_page:
        for ident in selected:
            item, start = items[ident], perf_counter()
            profile = item["profile"]
            storage = auth.get(profile)
            if storage is None and config["env"] == workspace.MAIN_ENV:
                storage = connect.storage_path(session, profile)
            context, page = new_page(storage)
            run_id = "r" + uuid4().hex[:10]
            base = record_names.replay_stem(config["test_prefix"], record_names.case_slug(session, ident, item))
            prefix = f"{base}{run_id}_"
            operations = _operations(session, ident, page, config, lambda label: prefix + record_names.slug(label),
                                     1000 * item.get("timeout_s", 8))
            checked, failed_step = 0, None

            def record(step, action):
                nonlocal failed_step, checked
                session.require("EXECUTE", "REPORT", "DONE")
                failed_step = step["n"]
                observed = action()
                checked += 1
                return observed

            status, reason, category = "PASS", "", ""
            try:
                _login(page, config, profiles[profile])
                case_plan.execute(item["steps"], operations.handlers(), record)
                auth[profile] = context.storage_state()
            except UnexpectedOutcome as error:
                status, reason, category = "FAIL", str(error), "application"
            except Exception as error:
                reason = str(error).splitlines()[0] or type(error).__name__
                stopped = session.state().get("stopped")
                status = "CANCELLED" if stopped else "BLOCKED"
                category = "precondition" if isinstance(error, (MissingPrecondition, connect.LoginFailed)) else "automation"
            finally:
                context.close()
            elapsed = round(perf_counter() - start, 3)
            replays.record(session, ident, status, run_id=run_id, env=config["env"], prefix=prefix,
                           runner="planned", reason=reason, category=category, timing={"total_s": elapsed},
                           **({"failed_step": failed_step} if status != "PASS" and failed_step else {}))
            result["runs"].append({"case": ident, "status": status, "steps_checked": checked,
                                   "elapsed_s": elapsed, "reason": reason, "run_id": run_id})
            if status == "CANCELLED":
                break
    return result
