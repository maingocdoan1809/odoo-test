"""Measure the judges with claims that are certainly false, and reopen what an unreliable judge approved.

`oqa session calibrate` takes a few cases whose judges said PASS and makes a control case of each: a copy of its pack in which one claim is
replaced by a claim that cannot be true (a label that exists nowhere on the page). The control waits among the real cases and is judged
through the same commands, so a judge that says "yes" to everything shows itself. A control is kept out of reports, summaries and the
repair queue (selected=0). A judge that answered "yes" to a false claim has its approvals reopened: every PASS it gave goes back to
`pending` and must be judged again by agents that are not in the excluded list.
"""
import random
import re
import shutil
from pathlib import Path

from .. import OqaError, paths, store
from . import judge_pack as jp
from . import verdict as vd
from .context import case_dir

BRACKET = re.compile(r"\[[^\]]+\]")
# Labels a form could plausibly have. One that is on no part of the page is chosen, so the claim is false and still reads like the others.
LABELS = ("承認", "印刷", "エクスポート", "削除", "複製", "アーカイブ", "Approve", "Print", "Duplicate", "Delete", "Xác nhận", "Phê duyệt", "Gửi duyệt")
NEGATIVE = re.compile(
    r"(?:không\s+(?:hiển\s+thị|xuất\s+hiện|có|tồn\s+tại|thấy)|bị\s+ẩn|phải\s+ẩn|vắng\s+mặt|"
    r"\b(?:not\s+(?:visible|displayed|shown|present)|must\s+not|absent|hidden|disappear(?:s|ed)?|no\s+longer)\b|"
    r"非表示|表示されない|表示しない|存在しない)",
    re.I,
)


def is_negative_claim(text):
    """True when the claim asserts absence/hiding; swapping its [label] for a missing label would leave it TRUE."""
    return bool(NEGATIVE.search(str(text or "")))


def _label(page_text, rng):
    free = [x for x in LABELS if jp.norm(x) not in jp.norm(page_text)]
    return rng.choice(free) if free else "ZQ" + "".join(rng.choice(jp.ALPHABET) for _ in range(4))


def mutate(text, rng, page_text=""):
    """The claim made false: its first [label] replaced by a label that is on no part of the page; a negative claim or one
    without brackets gets a positive false requirement so it cannot stay true."""
    label = _label(page_text, rng)
    if BRACKET.search(text) and not is_negative_claim(text):
        return BRACKET.sub(f"[{label}]", text, count=1)
    return f"Hiển thị mục [{label}] trên màn hình"


def _fake_id(source, taken, rng):
    """An id in the format of the workbook's own ids (57 -> 341, AL01 -> AL347), not one that is in use."""
    while True:
        cid = re.sub(r"\d+", lambda m: str(int(m.group()) + rng.randint(100, 400)), source, count=1) if re.search(r"\d", source) else f"{source}-{rng.randint(10, 99)}"
        if cid not in taken:
            return cid


def sources(sid):
    from . import judge
    out = []
    for c in store.cases(sid):
        j = judge.judge_of(c)
        if c["selected"] and not j.get("control") and j.get("state") == "done" and j.get("outcome") == vd.PASS and j.get("folder") and j.get("claims"):
            out.append(c)
    return out


def create(sid, count=2, seed=None):
    """Make `count` controls from cases judged PASS. Returns [{"control": id, "source": id}]."""
    from . import judge
    if not judge.enabled(sid):
        raise OqaError("This session was not started with judges.")
    rng = random.Random(seed)
    pool = sources(sid)
    if not pool:
        raise OqaError("No case was judged PASS yet: there is nothing to build a control from.")
    made = []
    for src in rng.sample(pool, min(count, len(pool))):
        j = judge.judge_of(src)
        folder = Path(j["folder"])
        cid = _fake_id(src["id"], {c["id"] for c in store.cases(sid)}, rng)
        target = case_dir(sid, cid) / "judge" / "a1"                # where a real case keeps its first pack
        shutil.copytree(folder, target)
        pack = paths.read_json(target / "pack.json")
        pack["text"] = paths.read_json(target / "elements.json").get("text", "")
        for role in jp.ROLES:                                     # the copy's pictures, not the source's
            pack["roles"][role]["image"] = str(target / Path(pack["roles"][role]["image"]).name)
        candidates = [c for c in pack["claims"] if not is_negative_claim(c["text"])] or pack["claims"]
        claim = rng.choice(candidates)
        claim.update(text=mutate(claim["text"], rng, pack.get("text", ""))[:600], source="")
        pack.update(raw=vd.GREEN, error="", flags=[], script=None)
        pack.pop("text", None)
        paths.write_json(target / "pack.json", pack)
        raw = {**(src["raw"] or {}), "id": cid, "key": cid}
        store.add_cases(sid, [raw])
        control = {"source": src["id"], "claim": claim["id"]}
        result = {"verdict": "PASS", "error": "", "steps": [], "judge": {
            "state": "pending", "raw": vd.GREEN, "attempt": 0, "rounds": 0, "answers": {}, "folder": str(target),
            "claims": len(pack["claims"]), "control": control}}
        store.update_case(sid, cid, selected=0, status="DONE", verdict="PASS", result=result)
        store.event(sid, "judge_needed", cid, {"raw": vd.GREEN, "error": ""})
        made.append({"control": cid, "source": src["id"]})
    return made


def controls(sid):
    from . import judge
    return [c for c in store.cases(sid) if judge.judge_of(c).get("control")]


def settle(sid, cid, result, rnd):
    """A control got its final answers: did each judge say the false claim does not hold? Reopen what a wrong judge approved."""
    j = result["judge"]
    last = j["answers"][str(rnd)]
    claim = j["control"]["claim"]
    status = (j["round_log"][-1]["statuses"] or {}).get(claim)
    by_agent = {a["agent"]: a["claims"][claim]["holds"] for a in last.values()}
    wrong = sorted(agent for agent, holds in by_agent.items() if holds == "yes")
    outcome = {vd.VIOLATED: "caught", vd.SATISFIED: "missed"}.get(status, "undecided")
    j.update(state="done", outcome="CONTROL", reason=f"false claim {claim}: {outcome}")
    result["verdict"] = "PASS"
    j["control"].update(result=outcome, by_agent=by_agent, wrong=wrong)
    store.update_case(sid, cid, result=result)
    store.event(sid, "calibration_control", cid, {"source": j["control"]["source"], "result": outcome, "by_agent": by_agent})
    reopened = reopen(sid, set(wrong)) if wrong else []
    return {"accepted": True, "case": cid, "outcome": "CONTROL", "control": outcome, "by_agent": by_agent, "reopened": reopened,
            "then": "the control is measured" + (f"; {len(reopened)} PASS of {', '.join(wrong)} are open again for other agents" if reopened else "")}


def reopen(sid, agents):
    """Every PASS that one of `agents` approved goes back to the judges; those agents may not answer it again."""
    from . import judge
    done = []
    for c in store.cases(sid):
        j = judge.judge_of(c)
        if not c["selected"] or j.get("control") or j.get("state") != "done" or j.get("outcome") != vd.PASS or not j.get("rounds"):
            continue
        used = {a["agent"] for a in (j["answers"].get(str(j["rounds"])) or {}).values()}
        if not used & agents:
            continue
        result = dict(c["result"])
        j = dict(j)
        j.update(state="pending", rounds=0, answers={}, round_log=[], outcome=None, reason="reopened: a judge missed a false claim",
                 exclude=sorted(set(j.get("exclude") or []) | agents), history=[*(j.get("history") or []), {"answers": j["answers"], "round_log": j.get("round_log")}])
        result["judge"] = j
        store.update_case(sid, c["id"], result=result)
        store.event(sid, "judge_reopened", c["id"], {"agents": sorted(agents)})
        done.append(c["id"])
    return done


def report(sid):
    """Counts of the controls and what each judge said: {controls, caught, missed, undecided, waiting, agents}."""
    from . import judge
    out = {"controls": 0, "caught": 0, "missed": 0, "undecided": 0, "waiting": 0, "agents": {}}
    for c in controls(sid):
        j = judge.judge_of(c)
        out["controls"] += 1
        if j["state"] == "pending":
            out["waiting"] += 1
            continue
        out[j["control"]["result"]] += 1
        for agent, holds in (j["control"].get("by_agent") or {}).items():
            row = out["agents"].setdefault(agent, {"right": 0, "wrong": 0, "unclear": 0})
            row["right" if holds == "no" else "wrong" if holds == "yes" else "unclear"] += 1
    return out
