"""The one road from a raw run result to a verdict.

run_group hands every finished case to `attach`: the tool captures the view pack and the case waits as `judge.state == "pending"`. Two
judges then answer through `oqa session judge` (the only door that changes a verdict of a judged session), each proving it opened its
own picture (a stamp the tool drew on it) and pointing at elements the tool numbered. `verdict.decide` turns the pair of answers into
the verdict. Nothing here asks a person.

What the code can force: order, schema, the stamp, that every `#N` and every quoted text exists in the pack, that the two judges are two
different agents, the round limit, and that a FAIL rests on a source in the approved text. What it cannot force: that a judge reads the
picture well. The second judge and the measured elements are there for that.
"""
import time

from .. import OqaError, paths, store
from . import calibrate
from . import judge_pack as jp
from . import verdict as vd
from .context import case_dir

HOLDS = ("yes", "no", "unclear")
BLOCK = ("confirmed", "refuted", "unclear")
MIN_WHY = 8
UNDETERMINED = "UNDETERMINED"


def mode(sid):
    sess = store.session(sid)
    data = (sess or {}).get("data") or {}
    explicit = data.get("judge_mode")
    if explicit in ("selective", "all", "off"):
        return explicit
    return "all" if data.get("judge") else "off"


def enabled(sid):
    return mode(sid) != "off"


def needs_judge(policy, verdict, flags):
    return policy == "all" or (policy == "selective" and (verdict in {"FAIL", "BLOCKED"} or bool(flags)))


def judge_of(case):
    return (case.get("result") or {}).get("judge") or {}


def folder_for(sid, cid, attempt):
    return case_dir(sid, cid) / "judge" / f"a{attempt}"


def pending(sid):
    """{case id: what it waits for} for every case whose verdict is not final yet."""
    out = {}
    for c in store.cases(sid):
        j = judge_of(c)
        if (c["selected"] or j.get("control")) and j.get("state") == "pending":      # a control waits among the real cases
            rnd = j["rounds"] + 1
            have = sorted((j.get("answers") or {}).get(str(rnd), {}))
            out[c["id"]] = {"raw": j["raw"], "round": rnd, "answered": have, "waiting_for": [r for r in jp.ROLES if r not in have]}
    return out


def attach(sid, case, res, page, attempt):
    """After a run, while `page` still shows the screen the case ended on: capture the pack and mark the case pending.
    Mutates `res`. A page that cannot be read ends as UNDETERMINED: a verdict nobody could check is not given."""
    raw = vd.raw_of(res["verdict"])
    if not res.get("steps") and res["verdict"] not in ("PASS", "FAIL"):
        res["judge"] = {"state": "code", "raw": raw, "attempt": attempt}          # no screen to judge (precheck, dead browser): code decided
        return
    folder = folder_for(sid, case["id"], attempt)
    judge = {"state": "pending", "raw": raw, "attempt": attempt, "rounds": 0, "answers": {}, "folder": str(folder), "at": time.time()}
    try:
        pack = jp.capture(page, folder)
        claims = jp.claims_for(case, res)
        paths.write_json(folder / "pack.json", {"salt": pack["salt"], "roles": pack["roles"], "claims": claims, "url": pack["url"],
                                                  "viewport": pack["viewport"], "raw": raw, "error": str(res.get("error") or "")[:600],
                                                  "script": res.get("script"), "flags": res.get("review_flags") or []})
        judge["claims"] = len(claims)
    except Exception as err:                                                       # noqa: BLE001 - any capture failure
        judge.update(state="done", outcome=UNDETERMINED, reason=f"no view pack: {type(err).__name__}: {err}"[:300])
        res.update(verdict="BLOCKED", error_class=UNDETERMINED, raw_verdict=res["verdict"],
                   error=f"{UNDETERMINED}: the screen could not be captured for the judges ({type(err).__name__}: {err})"[:400])
    res["judge"] = judge


def load_pack(sid, cid):
    c = store.case(sid, cid)
    j = judge_of(c)
    if not c or not j.get("folder"):
        raise OqaError(f"Case {cid} has no view pack (it was not judged: precheck, or a session without judges).")
    pack = paths.read_json(j["folder"] + "/pack.json")
    pack.update(paths.read_json(j["folder"] + "/elements.json"))
    return c, j, pack


def render(sid, cid, role):
    """What one judge reads. The verifier gets no raw verdict, no error, no script and no answer of the author: it judges the screen alone."""
    c, j, pack = load_pack(sid, cid)
    if role not in jp.ROLES:
        raise OqaError(f"role must be one of {', '.join(jp.ROLES)}")
    if j["state"] != "pending":
        raise OqaError(f"Case {cid} is already judged: {j.get('outcome')}.")
    rnd = j["rounds"] + 1
    lines = [f"CASE {cid}  round {rnd}/{vd.MAX_ROUNDS}  role {role}", f"PICTURE {pack['roles'][role]['image']}",
             "Open the picture (Read). A stamp is drawn at its bottom right corner: copy it exactly into the answer file as \"stamp\".",
             f"PAGE {pack['url']}  viewport {pack['viewport']}"]
    if role == "author":
        lines.append(f"RUN says {pack['raw']}: {pack['error'] or '(no error)'}")
        if pack["flags"]:
            lines.append("FLAGS " + ", ".join(pack["flags"]))
    if pack["raw"] == vd.BLOCKED_RAW:
        lines += ["QUESTION the run reports it is BLOCKED"
                  + (f": {pack['error']}" if role == "author" else "") + ". Does the screen confirm the block is real?",
                  'ANSWER {"role": "%s", "stamp": "...", "block": "confirmed|refuted|unclear", "block_why": "...", "block_refs": ["#N"]}' % role]
    else:
        lines.append("CLAIMS (answer each one: does it HOLD on the screen?)")
        for cl in pack["claims"]:
            lines.append(f"  {cl['id']}  {cl['text']}")
            for e in cl["evidence"]:
                lines.append(f"      picture of that step: {e['path']}  ({e['caption'][:80]})")
        lines.append('ANSWER {"role": "%s", "stamp": "...", "claims": [{"id": "S1.1", "holds": "yes|no|unclear", "refs": ["#N"], '
                     '"quote": "visible text (optional)", "evidence": "path (instead of refs, for an earlier step)", "why": "..."}]}' % role)
        lines.append("A claim about something that must be ABSENT: holds=yes, refs = the place where it would appear.")
    dispute = (j.get("round_log") or [])[-1:] if rnd > 1 else []
    if dispute:
        lines.append("PREVIOUS ROUND (both judges see it now): " + str(dispute[0].get("disputed")))
        for k, v in (dispute[0].get("detail") or {}).items():
            lines.append(f"  {k}: {v}")
    lines.append(f"ELEMENTS ({len(pack['elements'])}, numbered on the page the case ended on)")
    lines += [jp.element_line(e) for e in pack["elements"]]
    return "\n".join(lines)


def validate(pack, role, answers, raw, rnd=1):
    """Every reason the answer file is refused (empty: accepted)."""
    errors = []
    if not isinstance(answers, dict):
        return ["the answer file must be a JSON object"]
    if answers.get("role") != role:
        errors.append(f'"role" must be "{role}"')
    code = str(answers.get("stamp") or "").strip().upper()
    if jp.stamp_hash(code, pack["salt"]) != pack["roles"][role]["stamp_sha256"]:
        errors.append("\"stamp\" does not match the code drawn on YOUR picture: open the picture of your role and copy the code")
    by_id = {e["id"]: e for e in pack["elements"]}
    page_text = jp.norm(pack["text"])

    def refs_ok(refs, where):
        if not isinstance(refs, list) or not refs or not all(isinstance(r, str) for r in refs):
            errors.append(f"{where}: refs must be a list with at least one #N")
            return []
        bad = [r for r in refs if r not in by_id]
        if bad:
            errors.append(f"{where}: {', '.join(bad)} is not an element of the page (see ELEMENTS)")
        return [r for r in refs if r in by_id]

    if raw == vd.BLOCKED_RAW:
        if answers.get("block") not in BLOCK:
            errors.append('"block" must be confirmed, refuted or unclear')
        if len(str(answers.get("block_why") or "").strip()) < MIN_WHY:
            errors.append('"block_why" must say what the screen shows')
        if answers.get("block") != "unclear":
            refs_ok(answers.get("block_refs"), "block_refs")
        return errors
    claims = answers.get("claims")
    if not isinstance(claims, list):
        return errors + ['"claims" must be a list']
    wanted = {c["id"]: c for c in pack["claims"]}
    seen = [c.get("id") for c in claims if isinstance(c, dict)]
    for missing in sorted(set(wanted) - set(seen)):
        errors.append(f"claim {missing} is not answered")
    for extra in sorted(set(seen) - set(wanted)):
        errors.append(f"claim {extra} does not exist")
    if len(seen) != len(set(seen)):
        errors.append("a claim is answered twice")
    for a in claims:
        if not isinstance(a, dict) or a.get("id") not in wanted:
            continue
        cid = a["id"]
        if a.get("holds") not in HOLDS:
            errors.append(f"{cid}: holds must be yes, no or unclear")
            continue
        if len(str(a.get("why") or "").strip()) < MIN_WHY:
            errors.append(f"{cid}: why must say what you saw")
        if a["holds"] == "unclear":
            continue
        quote = jp.norm(a.get("quote"))
        if a.get("evidence"):
            shots = {e["path"]: e for e in wanted[cid]["evidence"]}
            shot = shots.get(a["evidence"])
            if shot is None:
                errors.append(f"{cid}: evidence must be one of the pictures listed under this claim")
            elif not quote:
                errors.append(f"{cid}: quote the text you read in that picture")
            elif quote not in jp.norm(shot["caption"] + shot["at"]):
                errors.append(f"{cid}: the quote is not in the caption of that picture")
            continue
        refs = refs_ok(a.get("refs"), cid)
        if quote and refs and quote not in jp.norm("".join(by_id[r]["text"] for r in refs)) and quote not in page_text:
            errors.append(f"{cid}: the quote is not visible text of {', '.join(refs)} or of the page")
    return errors


def _normalise(answers, raw):
    if raw == vd.BLOCKED_RAW:
        return {"block": answers["block"], "refs": answers.get("block_refs") or [], "why": answers["block_why"]}
    return {"claims": {a["id"]: {"holds": a["holds"], "refs": a.get("refs") or [], "evidence": a.get("evidence"),
                                   "why": a.get("why", ""), "quote": a.get("quote", "")} for a in answers["claims"]}}


def submit(sid, cid, role, agent, answers):
    """Record one judge's answers. Returns {"accepted": bool, ...}; when both judges of the round answered, the verdict is decided here."""
    if not enabled(sid):
        raise OqaError("This session was not started with judges: use `session triage` / `approve-pass`.")
    c, j, pack = load_pack(sid, cid)
    if j["state"] != "pending":
        raise OqaError(f"Case {cid} is already judged: {j.get('outcome')}. A judged case is not answered again.")
    if not str(agent or "").strip():
        raise OqaError("--agent is required: the name of the agent that answers (the verifier must be another agent than the author).")
    rnd = j["rounds"] + 1
    errors = validate(pack, role, answers, j["raw"], rnd)
    if agent in (j.get("exclude") or []):
        errors.append(f"{agent} may not answer this case again: a control showed it approves claims that are false")
    other = (j["answers"].get(str(rnd)) or {}).get("verifier" if role == "author" else "author")
    if other and other["agent"] == agent:
        errors.append("the author and the verifier must be two different agents (--agent)")
    if errors:
        store.event(sid, "judge_refused", cid, {"role": role, "errors": errors[:6]})
        return {"accepted": False, "case": cid, "role": role, "errors": errors}
    result = dict(c["result"])
    j = dict(j)
    j["answers"] = {**j["answers"], str(rnd): {**j["answers"].get(str(rnd), {}), role: {"agent": agent, "at": time.time(), **_normalise(answers, j["raw"])}}}
    result["judge"] = j
    store.update_case(sid, cid, result=result)
    round_answers = j["answers"][str(rnd)]
    if len(round_answers) < 2:
        return {"accepted": True, "case": cid, "role": role, "then": f"waiting for the {'verifier' if role == 'author' else 'author'} of round {rnd}"}
    return _evaluate(sid, cid, c, result, pack, rnd)


def _evaluate(sid, cid, case, result, pack, rnd):
    j = result["judge"]
    a, v = j["answers"][str(rnd)]["author"], j["answers"][str(rnd)]["verifier"]
    statuses, block, detail = {}, None, {}
    if j["raw"] == vd.BLOCKED_RAW:
        block = vd.block_status(a["block"], v["block"])
        detail["block"] = f"author {a['block']} ({a['why'][:80]}) / verifier {v['block']} ({v['why'][:80]})"
    else:
        for claim in pack["claims"]:
            k = claim["id"]
            statuses[k] = vd.claim_status({**a["claims"][k]}, {**v["claims"][k]}, pack["elements"])
            if statuses[k] == vd.DISAGREE:
                detail[k] = (f"author {a['claims'][k]['holds']} {a['claims'][k]['refs']} ({a['claims'][k]['why'][:80]}) / "
                             f"verifier {v['claims'][k]['holds']} {v['claims'][k]['refs']} ({v['claims'][k]['why'][:80]})")
    sources = {c["id"]: c["source"] for c in pack["claims"]}
    out = vd.decide(j["raw"], statuses, rnd, block, sources)
    j["round_log"] = [*j.get("round_log", []), {"round": rnd, "statuses": statuses, "block": block, "disputed": out.disputed, "detail": detail}]
    j["rounds"] = rnd
    if j.get("control") and out.kind != vd.AGAIN:
        return calibrate.settle(sid, cid, result, rnd)
    if out.kind == vd.AGAIN:
        store.update_case(sid, cid, result=result)
        store.event(sid, "judge_again", cid, {"round": rnd, "disputed": out.disputed})
        measured = {r: next(e for e in pack["elements"] if e["id"] == r) for k in out.disputed
                    for who in (a, v) for r in (who.get("claims", {}).get(k, {}).get("refs") or []) if r}
        return {"accepted": True, "case": cid, "outcome": vd.AGAIN, "reason": out.reason, "measured": measured,
                "then": f"both judges answer again: `oqa session pack --session {sid} --case {cid} --role author|verifier` shows the dispute"}
    return apply(sid, cid, case, result, out, pack)


def apply(sid, cid, case, result, out, pack=None):
    """Write the final verdict. The only place a judged case gets one."""
    j = result["judge"]
    was = result.get("error") or ""
    result["raw_verdict"] = result.get("raw_verdict") or case["verdict"]
    j.update(state="done", outcome=out.kind, reason=out.reason)
    if out.kind == vd.PASS:
        verdict, result["error"], result["error_class"] = "PASS", "", ""
    elif out.kind == vd.FAIL:
        verdict, result["error_class"] = "FAIL", "PRODUCT"
        refs = sorted({c["source"] for c in (pack or {}).get("claims", []) if c["id"] in out.violated and c["source"]})
        result["error"] = f"{was} | Judged FAIL: {out.reason}"[:900]
        result["triage"] = {"status": "done", "class": "product", "by": "judge", "bd_ref": "; ".join(refs), "note": out.reason,
                            "at": time.strftime("%Y-%m-%d %H:%M")}
    elif out.kind == vd.SCRIPT:
        verdict, result["error_class"] = "BLOCKED", "SCRIPT"
        result["error"] = f"Judged SCRIPT: {out.reason} (was: {was})"[:900]
    elif out.kind == vd.BLOCKED:
        verdict = "BLOCKED"                                                     # the block is real: its class (ENV, UI ...) stays
    else:
        verdict, result["error_class"] = "BLOCKED", UNDETERMINED
        result["error"] = f"{UNDETERMINED}: {out.reason}"[:900]
    result["verdict"] = verdict
    store.update_case(sid, cid, verdict=verdict, result=result)
    store.event(sid, "case_judged", cid, {"verdict": verdict, "outcome": out.kind, "reason": out.reason[:300]})
    return {"accepted": True, "case": cid, "outcome": out.kind, "verdict": verdict, "reason": out.reason,
            "then": _then(sid, out.kind)}


def _then(sid, kind):
    left = pending(sid)
    if kind == vd.SCRIPT:
        return f"the script must be fixed: `oqa session repair --session {sid}`" + (f"; still to judge: {', '.join(sorted(left))}" if left else "")
    return f"still to judge: {', '.join(sorted(left))}" if left else "every case is judged"
