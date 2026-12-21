"""A BLOCKED or ERROR case is not the end: the coordinator edits the script and the case runs again, up to MAX_REPAIRS times.

`oqa session repair` lists what needs an edit (error, class, the o.free('ui') calls the tool suggested, what to do);
`oqa session repair --run` reruns only the cases whose script changed since the failed attempt. A case whose script is
unchanged is not rerun: a rerun without an edit cannot fix anything. After MAX_REPAIRS edits the case stays BLOCKED with
repair_exhausted, and the session can close. ENV (missing module or setting) and PRODUCT (a FAIL candidate) are not repaired by editing."""
from .. import paths, store
from .repair_queue import (MAX_REPAIRS, REPAIRABLE_VERDICTS, _file, _sha as _sha, _used,
                           open_count as open_count, queue as queue)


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
