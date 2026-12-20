"""A BLOCKED or ERROR case is not the end: the coordinator edits the script and the case runs again, up to MAX_REPAIRS times.

`oqa session repair` lists what needs an edit (error, class, the o.free('ui') calls the tool suggested, what to do);
`oqa session repair --run` reruns only the cases whose script changed since the failed attempt. A case whose script is
unchanged is not rerun: a rerun without an edit cannot fix anything. After MAX_REPAIRS edits the case stays BLOCKED with
repair_exhausted, and the session can close. ENV (missing module or setting) and PRODUCT (a FAIL candidate) are not repaired by editing."""
import hashlib
from pathlib import Path

from .. import paths, store
from .taxonomy import GUIDANCE

MAX_REPAIRS = 2
REPAIRABLE_VERDICTS = ("BLOCKED", "ERROR", "NEEDS_SETUP")
NOT_BY_EDITING = ("ENV", "PRODUCT", "UNDETERMINED", "DEPENDENCY")


def _file(sid):
    from .context import session_dir
    return session_dir(sid) / "repairs.json"


def _used(sid):
    f = _file(sid)
    return paths.read_json(f) if f.is_file() else {}


def _sha(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest() if path and Path(path).is_file() else None


def queue(sid, scripts=None):
    """Cases that still wait for a script edit, with everything the coordinator needs to make it."""
    from .batch import _script_for
    used, items = _used(sid), []
    for c in store.cases(sid):
        r = c.get("result") or {}
        if not c["selected"] or c["verdict"] not in REPAIRABLE_VERDICTS or r.get("repair_exhausted"):
            continue
        if (r.get("judge") or {}).get("state") == "pending":      # a raw result: the judges decide first whether it is a script problem
            continue
        cls = r.get("error_class") or ""
        if cls in NOT_BY_EDITING and not r.get("tool_gap"):
            continue
        n = used.get(c["id"], 0)
        script = _script_for(sid, c, scripts)
        items.append({"case": c["id"], "verdict": c["verdict"], "error_class": cls, "error": str(r.get("error") or "")[:1500],
                      "failed_step": next((s["n"] for s in r.get("steps", []) if s.get("status") in ("BLOCKED", "ERROR", "FAIL")), None),
                      "suggest": (r.get("tool_gap") or {}).get("suggest", []), "guidance": GUIDANCE.get(cls, ""),
                      "script": str(script) if script else None, "repairs_left": MAX_REPAIRS - n,
                      "edited": bool(script) and bool(r.get("script_sha256")) and _sha(script) != r["script_sha256"]})
    return items


def run(sid, scripts=None, **run_kw):
    """Rerun the queued cases whose script was edited; count one repair for each. Returns (rerun ids, still waiting for an edit)."""
    from . import batch
    from .. import store as st
    items = queue(sid, scripts)
    used = _used(sid)
    go = [i["case"] for i in items if i["edited"]]
    waiting = [i["case"] for i in items if not i["edited"]]
    before = {cid: st.case(sid, cid) for cid in go}
    for cid in go:
        used[cid] = used.get(cid, 0) + 1
        st.update_case(sid, cid, status="QUEUED", verdict=None)
    paths.write_json(_file(sid), used)
    if go:
        st.event(sid, "repair_run", data={"cases": go})
        try:
            batch.run_session(sid, ids=set(go), scripts=scripts, **run_kw)
        except BaseException:
            # The run died before a verdict: put the cases back and give the repair back, or they hang in QUEUED outside queue().
            for cid, old in before.items():
                if not st.case(sid, cid).get("verdict"):
                    st.update_case(sid, cid, status=old["status"], verdict=old["verdict"])
                    used[cid] -= 1
            paths.write_json(_file(sid), used)
            raise
        for cid in go:
            c = st.case(sid, cid)
            r = dict(c.get("result") or {})
            if c["verdict"] in REPAIRABLE_VERDICTS and used[cid] >= MAX_REPAIRS:
                r["repair_exhausted"] = True
                st.update_case(sid, cid, result=r)
    return go, waiting


def open_count(sid):
    return len(queue(sid))


def give_up(sid, ids=None, scripts=None):
    """Stop repairing: the queued cases (or only ids) stay BLOCKED with repair_exhausted, so the session can close."""
    from . import batch
    done = []
    for i in queue(sid, scripts):
        if ids and i["case"] not in ids:
            continue
        r = dict(store.case(sid, i["case"]).get("result") or {})
        r.update(repair_exhausted=True, repair_given_up=True)
        store.update_case(sid, i["case"], result=r)
        done.append(i["case"])
    if done:
        store.event(sid, "repair_given_up", data={"cases": done})
    return done, batch.finish_if_ready(sid)
