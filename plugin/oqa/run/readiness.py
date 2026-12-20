"""Environment readiness gate: what the selected cases need from the environment, checked before any case runs.

A case that needs something the workspace lacks (a profile with a saved password, PgAdmin, a clock the tool cannot set)
must not reach the browser: it would end BLOCKED after the browser opened, and the run report would look like a product
result. `check` lists every requirement and who needs it; `unresolved` is what still stops the run. Only the user can lift
a requirement (`waive`, with the user's own words stored in the event), never the coordinator on its own.

Requirements (id -> how it is checked):
- profile:<name>   the analysis profile exists in the workspace and a password is saved for it on the environment.
- pgadmin          a case reads the database (SELECT, "DB:", "Kiểm tra DB") and PgAdmin is configured and answers over HTTP.
- clock            a case sets today's date or time ("Hôm nay là", "Thời điểm hiện tại"): the tool cannot change the clock,
                   so it only passes when the user waives it.
The language is checked by `gates.check_and_sync_lang`, not here.
"""
import re
import urllib.error
import urllib.request

from .. import OqaError, store, workspace

DB_READ = re.compile(r"\bSELECT\b|pgadmin|\bDB\s*:|ki[ểe]m tra[^.\n]{0,20}\b(?:DB|database)\b", re.I)
CLOCK = re.compile(r"Hôm nay là|Thời điểm hiện tại|Giờ chạy cron|Chạy cron lúc|Hiện tại là|đầu tháng \d|ngày \d{1,2}/\d{1,2}\b|\d{1,2}:\d{2}\s*JST", re.I)


def _text(case):
    analysis = case.get("analysis") or {}
    raw = case.get("raw") or {}
    parts = [raw.get("precondition", ""), raw.get("steps", ""), raw.get("expected", ""), raw.get("data", "")]
    for step in analysis.get("steps", []):
        parts += [step.get("action", ""), step.get("expected", "")]
    for item in analysis.get("setup", []):
        parts.append(str(item.get("what", "")))
    return " ".join(str(p) for p in parts)


def _targets(sid, ids=None):
    return [c for c in store.cases(sid) if c["selected"] and c["verdict"] != "PASS" and (not ids or c["id"] in ids)]


def _pgadmin_reachable(url, timeout=3):
    try:
        urllib.request.urlopen(url, timeout=timeout)       # any HTTP answer (even 302/403) means the server is up
        return True
    except urllib.error.HTTPError:
        return True
    except Exception:                                      # noqa: BLE001 - refused, DNS, timeout
        return False


def requirements(sid, ids=None, *, reachable=_pgadmin_reachable):
    """[{id, kind, status ok|missing, cases, detail, fix}] for the target cases."""
    sess = store.session(sid)
    ws = workspace.load(sess["ws"])
    env_name = (sess.get("data") or {}).get("env") or "main"
    cases = _targets(sid, ids)
    wanted = {}
    for c in cases:
        profile = (c.get("analysis") or {}).get("profile") or (sess.get("data") or {}).get("profile") or "admin"
        wanted.setdefault(f"profile:{profile}", []).append(c["id"])
        text = _text(c)
        if DB_READ.search(text):
            wanted.setdefault("pgadmin", []).append(c["id"])
        if CLOCK.search(text):
            wanted.setdefault("clock", []).append(c["id"])
    saved = set(workspace.secret_keys(sess["ws"]))
    out = []
    for rid, ids_ in sorted(wanted.items()):
        kind = rid.split(":")[0]
        if kind == "profile":
            name = rid.split(":", 1)[1]
            profiles = ws.get("profiles") or {}
            if name not in profiles:
                status, detail = "missing", f"workspace {ws['name']} has no profile {name!r} (profiles: {', '.join(sorted(profiles)) or 'none'})"
                fix = f"`oqa ws add {ws['name']} ...` or edit workspace.json to add profile {name!r}, then `oqa ws password {ws['name']} --env {env_name} --profile {name}`"
            elif f"{env_name}/{name}" not in saved:
                status, detail = "missing", f"profile {name!r} has no saved password on {env_name}"
                fix = f"`oqa ws password {ws['name']} --env {env_name} --profile {name}`"
            else:
                status, detail, fix = "ok", f"profile {name!r} with saved password", ""
        elif kind == "pgadmin":
            cfg = (ws.get("pgadmin") or {}).get(env_name) or {}
            if not cfg.get("url"):
                status, detail, fix = "missing", f"cases read the database but workspace has no pgadmin config for {env_name}", "add `pgadmin` to the workspace"
            elif not reachable(cfg["url"]):
                status, detail, fix = "missing", f"PgAdmin {cfg['url']} does not answer", f"start PgAdmin at {cfg['url']}"
            else:
                status, detail, fix = "ok", f"PgAdmin {cfg['url']} answers", ""
        else:
            status = "missing"
            detail = "the case sets today's date or time; the tool cannot change the clock, so the check cannot be done on screen"
            fix = "only the user can waive it (`oqa session env-gate --waive clock --user-said \"...\"`)"
        out.append({"id": rid, "kind": kind, "status": status, "cases": ids_, "detail": detail, "fix": fix})
    return out


def waivers(sid):
    """{requirement id: set of case ids or None (all)} lifted by the user."""
    lifted = {}
    for ev in store.events(sid):
        if ev["kind"] != "env_waived":
            continue
        data = ev.get("data") or {}
        rid, cases = data.get("requirement"), data.get("cases")
        lifted[rid] = None if not cases else (lifted.get(rid) or set()) | set(cases)
    return lifted


def unresolved(sid, ids=None, **kw):
    """Requirements still missing for some target case, after the user's waivers."""
    lifted, out = waivers(sid), []
    for item in requirements(sid, ids, **kw):
        if item["status"] == "ok":
            continue
        if item["id"] in lifted:
            allowed = lifted[item["id"]]
            left = [] if allowed is None else [c for c in item["cases"] if c not in allowed]
            if not left:
                continue
            item = {**item, "cases": left}
        out.append(item)
    return out


def waive(sid, requirement, user_said, cases=None):
    """Record that the user accepted running without `requirement`. `user_said` must be the user's own words."""
    if not (user_said or "").strip():
        raise OqaError("A waiver needs what the user said (--user-said \"...\"): only the user lifts an environment requirement.")
    known = {i["id"] for i in requirements(sid)}
    if requirement not in known:
        raise OqaError(f"No requirement {requirement!r} for this session. Known: {', '.join(sorted(known)) or 'none'}.")
    store.event(sid, "env_waived", data={"requirement": requirement, "cases": cases or [], "user_said": user_said.strip()})


def report(sid, ids=None, **kw):
    """Full report for `oqa session env-gate`: every requirement, what is left, and the next command."""
    items = requirements(sid, ids, **kw)
    left = unresolved(sid, ids, **kw)
    store.event(sid, "env_gate", data={"ok": not left, "missing": [i["id"] for i in left]})
    return {"session": sid, "ok": not left, "requirements": items, "unresolved": left,
            "then": (f"run `oqa session env-check --session {sid}`, then the sitemap" if not left else
                     "fix the environment, or ask the user to waive: the run does not start while a requirement is missing")}


def require(sid, ids=None):
    """Gate for `oqa batch` / `oqa session run`."""
    left = unresolved(sid, ids)
    if left:
        lines = "; ".join(f"{i['id']} (cases {', '.join(i['cases'][:8])}{'...' if len(i['cases']) > 8 else ''}): {i['detail']}. Fix: {i['fix']}" for i in left)
        raise OqaError(f"Gate blocked (environment): {lines}. Check again with `oqa session env-gate --session {sid}`; "
                       f"run only the ready cases with `--cases`, or the user may waive a requirement.")


def view(sid, ids=None, **kw):
    """For the dashboard: every requirement with `waived` set when the user lifted it, and the ids still stopping the run."""
    left = {i["id"] for i in unresolved(sid, ids, **kw)}
    items = [{**i, "waived": i["status"] != "ok" and i["id"] not in left} for i in requirements(sid, ids, **kw)]
    return {"items": items, "unresolved": sorted(left)}
