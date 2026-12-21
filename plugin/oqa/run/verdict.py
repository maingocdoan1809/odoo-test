"""The final verdict of a case, decided by this table and by nothing else.

The runner only reports a raw outcome (GREEN, RED, BLOCKED_RAW). Two judges (an author and an independent verifier) answer, claim by claim,
whether the screen shows what the approved text says. This module turns their answers into one verdict. It never reads prose and never
asks a person: what the judges cannot settle in MAX_ROUNDS stays UNDETERMINED and is reported as such.

claim status (from the two answers of one claim)
    satisfied   both say the claim holds and point at the same place on the screen
    violated    both say it does not hold and point at the same place
    disagree    anything else (one yes and one no, unclear, different places)

case outcome
    raw     claims                     outcome
    GREEN   all satisfied              PASS
    GREEN   some violated              SCRIPT   the script passed what the screen contradicts: too lenient, repair it
    RED     all satisfied              SCRIPT   the script failed what the screen shows: it measured wrong, repair it
    RED     some violated              FAIL     product defect; needs the BD or testcase source of the violated claim
    BLOCKED block confirmed by both    BLOCKED  the block is real; its error class (ENV, UI ...) stays
    BLOCKED block refuted by both      SCRIPT   the screen shows the action is possible: repair it
    any     a disagreement             AGAIN    another round with the measured data of the disputed claims, up to MAX_ROUNDS
    any     still a disagreement       UNDETERMINED
"""
from dataclasses import dataclass, field

FINAL = {"PASS", "FAIL", "BLOCKED"}

MAX_ROUNDS = 2
GREEN, RED, BLOCKED_RAW = "GREEN", "RED", "BLOCKED_RAW"
SATISFIED, VIOLATED, DISAGREE = "satisfied", "violated", "disagree"
PASS, FAIL, BLOCKED, SCRIPT, AGAIN, UNDETERMINED = "PASS", "FAIL", "BLOCKED", "SCRIPT", "AGAIN", "UNDETERMINED"


def raw_of(verdict):
    """The runner's verdict (PASS, FAIL, BLOCKED, ERROR, NEEDS_SETUP) as a raw outcome."""
    return {"PASS": GREEN, "FAIL": RED}.get(verdict, BLOCKED_RAW)


def overlaps(a, b):
    """Two elements point at the same place when one contains the other or they share at least half of the smaller one."""
    if a is None or b is None:
        return False
    if a.get("id") == b.get("id"):
        return True
    ax2, ay2, bx2, by2 = a["x"] + a["w"], a["y"] + a["h"], b["x"] + b["w"], b["y"] + b["h"]
    w, h = min(ax2, bx2) - max(a["x"], b["x"]), min(ay2, by2) - max(a["y"], b["y"])
    if w <= 0 or h <= 0:
        return False
    return w * h >= 0.5 * min(a["w"] * a["h"], b["w"] * b["h"])


def same_place(refs_a, refs_b, elements, evidence_a=None, evidence_b=None):
    """refs_*: element ids an answer pointed at. evidence_*: the picture an answer relied on instead of the live view."""
    if evidence_a or evidence_b:
        # Both relied on a picture of the step: judge.validate already refused any picture that is not listed under this claim, so two
        # different pictures of the same step are the same place. One on a picture and one on the live page looked at different states.
        return bool(evidence_a) and bool(evidence_b)
    by_id = {e["id"]: e for e in elements}
    return any(overlaps(by_id.get(x), by_id.get(y)) for x in refs_a for y in refs_b)


def claim_status(a, b, elements):
    """a, b: the author's and the verifier's answer to one claim ({holds, refs, evidence})."""
    if a["holds"] == "yes" and b["holds"] == "yes" or a["holds"] == "no" and b["holds"] == "no":
        if not same_place(a.get("refs") or [], b.get("refs") or [], elements, a.get("evidence"), b.get("evidence")):
            return DISAGREE
        return SATISFIED if a["holds"] == "yes" else VIOLATED
    return DISAGREE


def block_status(a, b):
    """a, b: 'confirmed' | 'refuted' | 'unclear' from each judge."""
    return a if a == b and a in ("confirmed", "refuted") else DISAGREE


@dataclass
class Outcome:
    kind: str                      # PASS FAIL BLOCKED SCRIPT AGAIN UNDETERMINED
    reason: str
    disputed: list = field(default_factory=list)
    violated: list = field(default_factory=list)


def decide(raw, statuses, rounds, block=None, sources=None):
    """raw: GREEN|RED|BLOCKED_RAW. statuses: {claim id: satisfied|violated|disagree}. rounds: complete rounds so far (1 after the first pair).
    block: block_status() for a BLOCKED_RAW case. sources: {claim id: where the approved text says so} for the claims a FAIL would rest on."""
    sources = sources or {}
    if raw == BLOCKED_RAW:
        if block == "confirmed":
            return Outcome(BLOCKED, "both judges confirm the block on the screen")
        if block == "refuted":
            return Outcome(SCRIPT, "both judges see on the screen that the blocked action is possible")
        return _again(rounds, [], "the judges disagree whether the block is real")
    disputed = sorted(k for k, v in statuses.items() if v == DISAGREE)
    if disputed:
        return _again(rounds, disputed, "the judges disagree on " + ", ".join(disputed))
    violated = sorted(k for k, v in statuses.items() if v == VIOLATED)
    if not statuses:
        return Outcome(UNDETERMINED, "no claim was judged")
    if raw == GREEN:
        if violated:
            return Outcome(SCRIPT, "the script passed but the screen contradicts " + ", ".join(violated), violated=violated)
        return Outcome(PASS, "both judges see every claim on the screen")
    if not violated:
        return Outcome(SCRIPT, "the script failed but both judges see every claim on the screen")
    missing = [k for k in violated if not sources.get(k)]
    if missing:
        return Outcome(UNDETERMINED, "a FAIL needs the source of the violated claim in the approved text: missing for " + ", ".join(missing),
                       violated=violated)
    return Outcome(FAIL, "both judges see the screen contradict " + ", ".join(violated), violated=violated)


def _again(rounds, disputed, why):
    if rounds < MAX_ROUNDS:
        return Outcome(AGAIN, why, disputed=disputed)
    return Outcome(UNDETERMINED, why + f" after {rounds} rounds", disputed=disputed)
