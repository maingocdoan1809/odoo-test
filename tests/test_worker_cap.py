"""How many case workers may hold a case at once: five by default, set with OQA_MAX_WORKERS, never beyond the ceiling."""
import pytest

from oqa import claims, dispatch, dispatch_requests, view
from oqa.state import GateError
from test_evidence_replay import approved


@pytest.mark.parametrize("value, expected", [(None, 5), ("", 5), ("abc", 5), ("12", 12), (" 8 ", 8), ("0", 1), ("-3", 1), ("999", claims.WORKERS_CEILING)])
def test_the_cap_follows_the_environment(monkeypatch, value, expected):
    if value is None:
        monkeypatch.delenv("OQA_MAX_WORKERS", raising=False)
    else:
        monkeypatch.setenv("OQA_MAX_WORKERS", value)
    assert claims.max_workers() == expected


def test_plan_hands_out_no_more_cases_than_the_cap(session, ws, monkeypatch):
    approved(session, ws)
    free = claims.free_cases(session)
    assert len(free) >= 2
    monkeypatch.setenv("OQA_MAX_WORKERS", "1")
    assert len(dispatch.plan(session)["workers"]) == 1


def test_a_larger_cap_lets_more_workers_hold_cases(session, ws, monkeypatch):
    approved(session, ws)
    free = claims.free_cases(session)
    monkeypatch.setenv("OQA_MAX_WORKERS", str(len(free) + 3))
    held = dispatch.plan(session)["workers"]
    assert len(held) == len(free)
    assert dispatch_requests.slots(session) == (len(free), len(free) + 3)


def test_a_full_cap_refuses_one_more_claim(session, ws, monkeypatch):
    approved(session, ws)
    monkeypatch.setenv("OQA_MAX_WORKERS", "1")
    first, _ = claims.claim(session, "host-a")
    assert first
    second, why = claims.claim(session, "host-b")
    assert second is None and "All 1 case worker slots are occupied" in why
    with pytest.raises(GateError, match="All 1 case worker slots"):
        claims.assign(session, claims.free_cases(session)[0], "host-c")


def test_the_dashboard_shows_the_cap_in_use(session, ws, monkeypatch):
    approved(session, ws)
    monkeypatch.setenv("OQA_MAX_WORKERS", "7")
    assert view.worker_load([])["limit"] == 7


def test_plan_can_be_limited_to_the_cases_the_main_session_names(session, ws):
    approved(session, ws)
    free = claims.free_cases(session)
    wanted = free[-1]
    workers = dispatch.plan(session, cases=[wanted])["workers"]
    assert [w["case"] for w in workers] == [wanted]


def test_the_assistant_can_withdraw_its_own_question_and_the_workers_go_on(session, ws):
    approved(session, ws)
    session.ask("Run it again?", "ORD-001")
    with pytest.raises(GateError, match="waiting for the user"):
        session.require("EXECUTE", working=True)
    asked = session.withdraw()
    assert asked["question"] == "Run it again?"
    session.require("EXECUTE", working=True)                      # nothing blocks any more
    with pytest.raises(GateError, match="Nobody is waiting"):
        session.withdraw()


def test_withdrawing_grants_nothing_to_the_case(session, ws):
    approved(session, ws)
    with session.update() as state:
        state["attempts"]["ORD-001"] = 2
    session.ask("Run it again?", "ORD-001")
    session.withdraw()
    assert session.state()["attempts"]["ORD-001"] == 2                   # an answer would have given a fresh budget; withdrawing does not


def test_the_review_of_the_analysis_cannot_be_withdrawn(session, ws):
    with session.update() as state:
        state["waiting"] = {"question": "Review the cases in the dashboard.", "case": None, "review": True}
    with pytest.raises(GateError, match="Only a question asked"):
        session.withdraw()
