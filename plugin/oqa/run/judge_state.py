"""Read the configured judging policy and the recorded state for a case."""
from .. import store


def mode(sid):
    sess = store.session(sid)
    data = (sess or {}).get("data") or {}
    explicit = data.get("judge_mode")
    if explicit in ("selective", "all", "off"):
        return explicit
    return "all" if data.get("judge") else "off"


def enabled(sid):
    return mode(sid) != "off"


def judge_of(case):
    return (case.get("result") or {}).get("judge") or {}
