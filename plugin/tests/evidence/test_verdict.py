"""The decision table of oqa/run/verdict.py: every row of the docstring, and the rules that keep a judge from deciding alone."""
import pytest

from oqa.run import verdict as vd

EL = [{"id": "#1", "x": 0, "y": 0, "w": 100, "h": 40}, {"id": "#2", "x": 10, "y": 5, "w": 30, "h": 30},
      {"id": "#3", "x": 500, "y": 500, "w": 50, "h": 50}]


def ans(holds, *refs, evidence=None):
    return {"holds": holds, "refs": list(refs), "evidence": evidence}


@pytest.mark.parametrize("a,b,want", [
    (ans("yes", "#1"), ans("yes", "#1"), vd.SATISFIED),
    (ans("yes", "#1"), ans("yes", "#2"), vd.SATISFIED),          # #2 lies inside #1: the same place
    (ans("yes", "#1"), ans("yes", "#3"), vd.DISAGREE),           # two different places
    (ans("no", "#1"), ans("no", "#1"), vd.VIOLATED),
    (ans("yes", "#1"), ans("no", "#1"), vd.DISAGREE),
    (ans("yes", "#1"), ans("unclear"), vd.DISAGREE),
    (ans("unclear"), ans("unclear"), vd.DISAGREE),
    (ans("yes", evidence="a.png"), ans("yes", evidence="a.png"), vd.SATISFIED),
    (ans("yes", evidence="a.png"), ans("yes", evidence="b.png"), vd.SATISFIED),   # two pictures of the same step: the same place
    (ans("no", evidence="a.png"), ans("no", evidence="b.png"), vd.VIOLATED),
    (ans("yes", evidence="a.png"), ans("yes", "#1"), vd.DISAGREE),
])
def test_claim_status(a, b, want):
    assert vd.claim_status(a, b, EL) == want


def test_raw_outcomes():
    assert [vd.raw_of(v) for v in ("PASS", "FAIL", "BLOCKED", "ERROR", "NEEDS_SETUP")] == [vd.GREEN, vd.RED, vd.BLOCKED_RAW, vd.BLOCKED_RAW, vd.BLOCKED_RAW]


S, V, D = vd.SATISFIED, vd.VIOLATED, vd.DISAGREE


@pytest.mark.parametrize("raw,statuses,rounds,block,sources,kind", [
    (vd.GREEN, {"a": S, "b": S}, 1, None, {}, vd.PASS),
    (vd.GREEN, {"a": S, "b": V}, 1, None, {"b": "BD!K1"}, vd.SCRIPT),       # the script passed what the screen contradicts
    (vd.RED, {"a": S, "b": S}, 1, None, {}, vd.SCRIPT),                      # the script failed what the screen shows (case 57)
    (vd.RED, {"a": S, "b": V}, 1, None, {"b": "BD!K1"}, vd.FAIL),
    (vd.RED, {"a": V}, 1, None, {}, vd.UNDETERMINED),                        # a FAIL without a source in the approved text is not given
    (vd.GREEN, {"a": S, "b": D}, 1, None, {}, vd.AGAIN),
    (vd.RED, {"a": S, "b": D}, 2, None, {}, vd.UNDETERMINED),                # still apart after MAX_ROUNDS
    (vd.GREEN, {}, 1, None, {}, vd.UNDETERMINED),                            # nothing was judged
    (vd.BLOCKED_RAW, {}, 1, "confirmed", {}, vd.BLOCKED),
    (vd.BLOCKED_RAW, {}, 1, "refuted", {}, vd.SCRIPT),
    (vd.BLOCKED_RAW, {}, 1, D, {}, vd.AGAIN),
    (vd.BLOCKED_RAW, {}, 2, D, {}, vd.UNDETERMINED),
])
def test_decision_table(raw, statuses, rounds, block, sources, kind):
    assert vd.decide(raw, statuses, rounds, block, sources).kind == kind


def test_a_disagreement_names_the_claims_to_settle_and_a_fail_names_the_violated_ones():
    again = vd.decide(vd.GREEN, {"S1.1": S, "S1.2": D, "S1.3": D}, 1)
    assert again.kind == vd.AGAIN and again.disputed == ["S1.2", "S1.3"]
    fail = vd.decide(vd.RED, {"S1.1": V, "S1.2": S}, 1, sources={"S1.1": "ref"})
    assert fail.kind == vd.FAIL and fail.violated == ["S1.1"]


def test_block_status_needs_two_equal_firm_answers():
    assert vd.block_status("confirmed", "confirmed") == "confirmed"
    assert vd.block_status("refuted", "refuted") == "refuted"
    assert vd.block_status("confirmed", "refuted") == vd.DISAGREE
    assert vd.block_status("unclear", "unclear") == vd.DISAGREE
