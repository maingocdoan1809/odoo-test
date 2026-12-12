"""Structured per-session run log (`runs.log`), summary report, and Advisor / Reviewer packets."""
import json
import re
import time
from collections import Counter
from pathlib import Path

from .. import OqaError, store
from .context import session_dir

_DEFAULT_VAL = re.compile(r"(?:got\s+(?:0(?:\.0+)?|false|null|\"\"|'')|=\s*'?0(?:\.0+)?'?\s*✓)$", re.I)


def log_path(sid):
    return session_dir(sid) / "runs.log"


def append(sid, cid, result, *, seconds=0.0, agent_calls=0, code_execs=0):
    """Append one structured JSONL record to `<session_dir>/runs.log` when a case finishes."""
    path = log_path(sid)
    path.parent.mkdir(parents=True, exist_ok=True)
    r = result or {}
    entry = {
        "at": time.strftime("%Y-%m-%d %H:%M:%S"),
        "case": cid,
        "verdict": r.get("verdict"),
        "seconds": round(float(seconds), 1),
        "run_seconds": r.get("seconds"),
        "agent_calls": agent_calls,
        "code_execs": code_execs,
        "fixes": r.get("fixes", 0),
        "free": len(r.get("free") or []),
        "error": str(r.get("error") or "")[:300],
    }
    with path.open("a", encoding="utf-8") as fh:
        fh.write(json.dumps(entry, ensure_ascii=False) + "\n")
    return entry


def read_log(sid):
    path = log_path(sid)
    if not path.is_file():
        return []
    out = []
    for line in path.read_text(encoding="utf-8").splitlines():
        try:
            out.append(json.loads(line))
        except ValueError:
            pass
    return out


def digest_runs(sid):
    notes = []
    for c in store.cases(sid):
        result = c["result"] or {}
        if result.get("fixes") or result.get("verdict") in ("FAIL", "BLOCKED"):
            notes.append(f"{c['id']} {result.get('verdict')} fixes={result.get('fixes')} error={str(result.get('error'))[:300]}")
    return notes


def _case_flags(c):
    r = c.get("result") or {}
    flags = []
    if r.get("free"):
        flags.append(f"uses_free({len(r['free'])})")
    steps = r.get("steps") or []
    ran_cron = any("ir.cron" in str(ev.get("at") or "") or "method_direct_trigger" in str(ev.get("caption") or "")
                   for s in steps for ev in s.get("evidence") or [])
    if any(ch.get("kind", "").startswith("raw ") for s in steps for ch in s.get("checks") or []):
        flags.append("uses_debug_data")
    if ran_cron and steps:
        last_checks = [ch.get("detail", "") for ch in (steps[-1].get("checks") or [])]
        if last_checks and any(_DEFAULT_VAL.search(d.strip()) for d in last_checks):
            flags.append("default_value_after_cron")
    return flags


def summary(sid):
    """Structured session summary: pass/fail/blocked counts, speed/calls, review flags, repeated errors, failures."""
    sess = store.session(sid)
    if not sess:
        raise OqaError(f"No session {sid}")
    cases = store.cases(sid)
    events = store.events(sid)
    counts = dict(Counter(c["verdict"] or c["status"] for c in cases if c["selected"]))
    agent_calls = sum(1 for e in events if e["kind"] == "agent_call")
    code_execs = sum(1 for e in events if e["kind"] == "code_exec")
    fixes = sum((c.get("result") or {}).get("fixes", 0) for c in cases if c["selected"])
    err_counter = Counter()
    for e in events:
        if e["kind"] in ("run", "lint") and (e.get("data") or {}).get("error"):
            err_counter[str(e["data"]["error"]).splitlines()[0][:120]] += 1
    review_flags = {c["id"]: f for c in cases if c["selected"] and c["verdict"] == "PASS" and (f := _case_flags(c))}
    failures = [{"case": c["id"], "verdict": c["verdict"] or c["status"],
                 "error": str((c.get("result") or {}).get("error") or "")[:240]}
                for c in cases if c["selected"] and c["verdict"] in ("FAIL", "BLOCKED")]
    return {
        "session": sid,
        "phase": sess["phase"],
        "counts": counts,
        "efficiency": {"agent_calls": agent_calls, "code_execs": code_execs, "fixes": fixes, "runs_logged": len(read_log(sid))},
        "review_flags": review_flags,
        "pending_reviews": pending_reviews(sid),
        "top_errors": [{"error": k, "count": v} for k, v in err_counter.most_common(8)],
        "failures": failures,
    }


def advise_packet(sid, cid):
    """Compact read-only diagnosis packet for `oqa-advisor` when a case repeats the same failure."""
    c = store.case(sid, cid)
    if not c:
        raise OqaError(f"No case {cid} in session {sid}")
    a = c.get("analysis") or {}
    evs = [e for e in store.events(sid, 0, cid) if e["kind"] in ("run", "lint", "repair_ready", "repair_rejected", "code_exec")]
    script = Path(c["script"]).read_text(encoding="utf-8-sig")[:6000] if c.get("script") and Path(c["script"]).is_file() else ""
    recent = [{"kind": e["kind"], "data": e.get("data")} for e in evs[-8:]]
    from . import patterns
    return {
        "session": sid, "case": cid, "title": c["raw"].get("title", ""),
        "precondition": c["raw"].get("precondition", ""),
        "steps": a.get("steps", []), "screens": a.get("screens", []),
        "knowledge": patterns.case_knowledge_update(sid, cid),
        "script": script, "recent_events": recent,
    }


def review_packet(sid, cid):
    """Independent final-verdict review packet for `oqa-reviewer`: expectations, checks, flags, and final screenshots."""
    c = store.case(sid, cid)
    if not c:
        raise OqaError(f"No case {cid} in session {sid}")
    r = c.get("result") or {}
    a = c.get("analysis") or {}
    steps = []
    for s in r.get("steps") or []:
        steps.append({
            "n": s["n"], "status": s.get("status"), "title": s.get("title"),
            "checks": [ch.get("detail") for ch in s.get("checks") or []],
            "images": [{"caption": ev.get("caption"), "path": ev.get("path")} for ev in s.get("evidence") or []],
        })
    return {
        "session": sid, "case": cid, "verdict": c.get("verdict"), "title": c["raw"].get("title", ""),
        "flags": _case_flags(c),
        "approved_steps": [{"n": s["n"], "action": s.get("action"), "expected": s.get("expected"),
                            "fields": s.get("fields"), "non_default_before": s.get("non_default_before")}
                           for s in a.get("steps") or []],
        "free_calls": r.get("free") or [],
        "executed_steps": steps,
    }


def pending_reviews(sid):
    """PASS cases whose independent review is still owed: a `review_required` event with no later `review_done`.
    The run does not leave RUN while one is pending, so a flagged PASS is never final without the review."""
    required, done = {}, {}
    for e in store.events(sid):
        if not e.get("case_id"):
            continue
        if e["kind"] == "review_required":
            required[e["case_id"]] = (e["rowid"], (e.get("data") or {}).get("flags") or [])
        elif e["kind"] == "review_done":
            done[e["case_id"]] = e["rowid"]
    out = {}
    for cid, (row, flags) in required.items():
        c = store.case(sid, cid)
        if c and c["selected"] and c["verdict"] == "PASS" and row > done.get(cid, 0):
            out[cid] = flags
    return out


def require_review(sid, cid):
    """Call when a case finishes: a PASS that carries a review flag owes an independent review (see pending_reviews)."""
    c = store.case(sid, cid)
    flags = _case_flags(c) if c and c["verdict"] == "PASS" else []
    if flags:
        store.event(sid, "review_required", cid, {"flags": flags})
    return flags


def settle_review(sid, cid, verdict, reason=""):
    """Record the reviewer's answer (APPROVE or REJECT); it clears the review owed by the latest review_required."""
    store.event(sid, "review_done", cid, {"verdict": verdict, "reason": str(reason)[:500]})


def waiting_for_review(sid, pause=1.0):
    """True, after a short pause, while a flagged PASS still owes its review: the run loop then goes round again
    instead of reporting. A PASS with a review flag is final only after `approve-pass` or `reject-pass`."""
    if not pending_reviews(sid):
        return False
    time.sleep(pause)
    return True
