"""Export the first pass through an oqa session without counting time spent on review."""

import argparse
import json
from collections import Counter
from pathlib import Path

from oqa import paths, store
from oqa.run.commands import summarize_commands


def first_event(events, kind, **data):
    return next((e for e in events if e["kind"] == kind and all(e["data"].get(k) == v for k, v in data.items())), None)


def elapsed(start, finish):
    return round(finish["at"] - start["at"], 3) if start and finish else None


def summarize(session, events, cases, target=600, manual_baseline=1200):
    created = first_event(events, "session_created")
    ready = first_event(events, "ready_for_review") or first_event(events, "phase", phase="REVIEW")
    confirmed = first_event(events, "confirmed")
    done = first_event(events, "phase", phase="DONE")
    if done:
        events = [e for e in events if e["rowid"] <= done["rowid"]]
    run_start = first_event([e for e in events if confirmed and e["rowid"] > confirmed["rowid"]], "phase", phase="RUN")
    report_start = first_event(events, "phase", phase="REPORT")
    report_done = first_event(events, "report")
    analysis = elapsed(created, ready)
    execution = elapsed(confirmed, done)
    active = round(analysis + execution, 3) if analysis is not None and execution is not None else None
    results = {}
    for case in cases:
        cid = case["id"]
        own = [e for e in events if e["case_id"] == cid]
        finished = (first_event(own, "case_done") or {}).get("data", {})
        replay = (first_event(own, "replay") or {}).get("data", {})
        replay_verdict = replay.get("status") or ("REFUSED" if first_event(own, "script_rules") else None)
        calls = [e["data"] for e in own if e["kind"] == "agent_call"]
        attempts = [e["data"] for e in own if e["kind"] == "run"]
        results[cid] = {
            "verdict": finished.get("verdict"), "replay": replay_verdict,
            "case_seconds": finished.get("seconds"), "replay_seconds": replay.get("seconds"),
            "agent_calls": calls, "attempts": attempts,
        }
    verdicts = Counter(r["verdict"] or "pending" for r in results.values())
    verified = sum(r["verdict"] == r["replay"] == "PASS" for r in results.values())
    return {
        "session": session["id"], "workspace": session["ws"], "phase": session["phase"],
        "benchmark_complete": bool(done), "case_count": len(cases), "target_seconds": target,
        "manual_reference_seconds": manual_baseline,
        "speedup_vs_manual_reference": round(manual_baseline / active, 2) if active else None,
        "intake_and_analysis_seconds": analysis, "review_wait_seconds": elapsed(ready, confirmed),
        "execution_replay_and_report_seconds": execution, "active_seconds": active,
        "target_met": active <= target if active is not None else None,
        "parallel_execution_and_replay_seconds": elapsed(run_start or confirmed, report_start),
        "report_seconds": elapsed(report_start, report_done),
        "verdict_counts": dict(verdicts), "verified_with_replay": verified,
        "all_cases_verified": verified == len(cases) and bool(cases),
        "commands": summarize_commands(events),
        "session_agent_calls": [e["data"] for e in events if e["kind"] == "agent_call" and e["case_id"] is None],
        "cases": results,
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--session", required=True)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--target", type=int, default=600)
    parser.add_argument("--manual-reference", type=int, default=1200)
    args = parser.parse_args()
    session = store.session(args.session)
    if not session:
        parser.error("session not found")
    events = store.events(args.session)
    selected = [case for case in store.cases(args.session) if case["selected"]]
    summary = summarize(session, events, selected, args.target, args.manual_reference)
    paths.write_json(args.out / "metrics.json", summary)
    paths.write_text(args.out / "timeline.jsonl", "".join(json.dumps(e, ensure_ascii=False) + "\n" for e in events))
    print(args.out.resolve())


if __name__ == "__main__":
    main()
