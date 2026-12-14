"""Schedule case attempts and close the report after execution and replay."""
import time
from concurrent.futures import FIRST_COMPLETED, ThreadPoolExecutor, wait

from .. import report, store
from . import runlog


def run(sid, workers, one, stop, *, drain, deadline=None, review_deadlines=None, replay_again=()):
    store.set_phase(sid, "RUN")
    replay_again = list(replay_again)
    with ThreadPoolExecutor(max_workers=workers) as pool:
        active = {}
        while not stop():
            if review_deadlines is not None:
                _expire_reviews(sid, review_deadlines, deadline)
            running = set(active.values())
            queued = [c["id"] for c in store.cases(sid)
                      if c["selected"] and c["status"] in ("QUEUED", "STOPPED") and c["id"] not in running]
            if deadline is not None and not deadline.remaining():
                for cid in queued:
                    result = {"verdict": "BLOCKED", "error": "Session time limit reached before execution", "steps": []}
                    store.update_case(sid, cid, status="DONE", verdict="BLOCKED", result=result, finished=time.time())
                    store.event(sid, "case_done", cid, {"verdict": "BLOCKED", "error": result["error"]})
                queued = []
            pending = (replay_again + [cid for cid in queued if cid not in replay_again])[:workers - len(active)]
            for cid in pending:
                if cid in replay_again:
                    replay_again.remove(cid)
                active[pool.submit(one, cid)] = cid
            if active:
                finished, _ = wait(active, timeout=1, return_when=FIRST_COMPLETED)
                for future in finished:
                    active.pop(future)
                    future.result()
                continue
            drain()
            if stop():
                break
            if runlog.waiting_for_review(sid) or not store.advance_if_idle(sid, "RUN", "REPORT"):
                time.sleep(0.5)
                continue
            report.write(sid)
            if stop() or store.advance_if_idle(sid, "REPORT", "DONE"):
                break
            store.set_phase(sid, "RUN")


def _expire_reviews(sid, review_deadlines, deadline):
    for cid in runlog.pending_reviews(sid):
        limit = review_deadlines.get(cid, deadline)
        if limit is None or limit.remaining():
            continue
        c = store.case(sid, cid)
        error = f"{limit.label} time limit reached before independent review"
        store.update_case(sid, cid, verdict="BLOCKED", result={**c["result"], "verdict": "BLOCKED", "error": error})
        runlog.settle_review(sid, cid, "TIMEOUT", error)


def unfinished_replays(sid, previous_phase):
    if previous_phase not in ("STOPPED", "RUN"):
        return []
    return [c["id"] for c in store.cases(sid) if c["selected"] and c["verdict"] == "PASS" and c["script"]
            and (not c["replay"] or c["replay"].get("interrupted"))]
