from types import SimpleNamespace

import pytest

from conftest import filled
from oqa import analysis, case_plan, claims, cli, dispatch, events, planned_run
from oqa.state import GateError
from oqa.store import SchemaError, write_json


def step(n, name, key, **args):
    return {"n": n, "action": f"Run operation {n}", "expected": f"Verify step {n}",
            "operation": {"id": key, "name": name, "args": args}}


def quote_steps():
    return [
        step(1, "customer.create", "customer"),
        step(2, "product.create", "product", price=100),
        step(3, "quote.create", "old", label="OLD"),
        step(4, "quote.expect_price", "initial", quote={"$step": "old"}, amount=100),
    ]


def test_plan_uses_outputs_from_the_current_run():
    steps = quote_steps()
    observed = []
    handlers = {
        "customer.create": lambda: {"id": 5},
        "product.create": lambda price: {"id": price},
        "quote.create": lambda label: {"id": 19, "label": label},
        "quote.expect_price": lambda quote, amount: observed.append((quote, amount)),
    }
    case_plan.execute(steps, handlers, lambda planned, run: run())
    assert observed == [({"id": 19, "label": "OLD"}, 100)]


@pytest.mark.parametrize("change, reason", [
    ({"quote": {"$step": "initial"}, "amount": 100}, "earlier quote"),
    ({"quote": {"$step": "customer"}, "amount": 100}, "earlier quote"),
    ({"quote": {"$step": "old"}, "amount": True}, "must be money"),
    ({"quote": {"$step": "old"}, "amount": float("inf")}, "must be money"),
])
def test_invalid_tail_is_refused_before_a_fixture_can_be_created(change, reason):
    steps = quote_steps()
    steps[-1]["operation"]["args"] = change
    with pytest.raises(ValueError, match=reason):
        case_plan.execute(steps, {}, lambda *_: pytest.fail("started to run before validation"))


def test_plan_needs_all_handlers_before_starting():
    with pytest.raises(ValueError, match="No runner for quote"):
        case_plan.execute(quote_steps(), {"customer.create": None, "product.create": None},
                          lambda *_: pytest.fail("started to run before binding its operations"))


def test_review_shows_operation_arguments_and_detects_plan_changes(session, ws):
    document = filled(session.cases(), ws)
    first = document["cases"][0]
    first["steps"] = quote_steps()
    analysis.validate(document, session.cases(), ws)
    strategy, review = analysis.strategy(document, session.cases(), ws)
    assert 'product.create {"price": 100}' in review
    assert analysis.verify_strategy(strategy, document)
    first["steps"][1]["operation"]["args"]["price"] = 120
    assert not analysis.verify_strategy(strategy, document)


def test_analysis_refuses_a_partly_structured_case(session, ws):
    document = filled(session.cases(), ws)
    first = document["cases"][0]
    first["steps"] = quote_steps()
    del first["steps"][2]["operation"]
    with pytest.raises(SchemaError, match="step 3 requires operation"):
        analysis.validate(document, session.cases(), ws)


def confirmed_plan(session, ws, only_first=True):
    document = filled(session.cases(), ws)
    first = document["cases"][0]
    first["steps"] = quote_steps()
    session.analysis_submitted(document=document)
    session.connected({})
    strategy, _ = analysis.strategy(document, session.cases(), ws, selected=[first["id"]] if only_first else None)
    write_json(session.dir / "strategy.json", strategy)
    session.strategy_ready(strategy["sha"])
    session.confirm_current("test")
    return document, first


def test_runner_refuses_tampering_after_confirmation(session, ws, monkeypatch):
    document, first = confirmed_plan(session, ws)
    first["steps"][1]["operation"]["args"]["price"] = 999
    write_json(session.dir / "analysis.json", document)
    monkeypatch.setattr(planned_run.browser, "launch", lambda: pytest.fail("browser started"))
    with pytest.raises(GateError, match="case plan has changed"):
        planned_run.run(session)
    assert session.state()["attempts"] == {}


def test_runner_leaves_a_database_evidence_case_for_the_worker(session, ws, monkeypatch):
    document = filled(session.cases(), ws)
    first = document["cases"][0]
    first["steps"] = quote_steps()
    first["steps"][-1]["evidence"] = "PgAdmin picture of resulting database rows"
    session.analysis_submitted(document=document)
    session.connected({})
    strategy, _ = analysis.strategy(document, session.cases(), ws, selected=[first["id"]])
    write_json(session.dir / "strategy.json", strategy)
    session.strategy_ready(strategy["sha"])
    session.confirm_current("test")
    monkeypatch.setattr(planned_run.browser, "launch", lambda: pytest.fail("browser started"))
    result = planned_run.run(session)
    assert result == {"runs": [], "not_supported": [first["id"]], "waiting": [], "browser_launches": 0}


@pytest.mark.parametrize("database", ["qa", "other"])
def test_authenticated_context_checks_the_database_without_opening_the_homepage(database, monkeypatch):
    config = {"url": "http://127.0.0.1:18069", "db": "qa"}
    account = {"login": "tester", "name": "Tester"}
    info = {"uid": 7, "username": "tester", "db": database}
    response = SimpleNamespace(json=lambda: {"result": info})
    page = SimpleNamespace(request=SimpleNamespace(post=lambda *_args, **_kwargs: response))
    monkeypatch.setattr(planned_run.connect, "reach", lambda *_args: pytest.fail("unnecessary navigation"))
    if database == config["db"]:
        planned_run._login(page, config, account)
    else:
        with pytest.raises(GateError, match="does not match"):
            planned_run._login(page, config, account)


def test_replay_requires_a_successful_planned_attempt(session, ws, monkeypatch):
    _, first = confirmed_plan(session, ws)
    session.begin_attempt(first["id"])
    session.finish_case(first["id"], "PASS")
    monkeypatch.setattr(planned_run.browser, "launch", lambda: pytest.fail("browser started"))
    result = planned_run.replay(session)
    assert result["not_supported"] == [first["id"]] and result["browser_launches"] == 0


def test_dispatch_executes_the_plan_before_leasing_an_unstructured_case(session, ws, monkeypatch):
    document, first = confirmed_plan(session, ws, only_first=False)
    planned = first["id"]
    decision = dispatch.plan(session, skip_knowledge=True)
    assert decision["planned_cases"] == [planned] and decision["workers"] == [] and claims.table(session) == {}

    def finish_plan(s, cases):
        assert cases == [planned] and not claims.table(s)
        s.begin_attempt(planned)
        s.finish_case(planned, "PASS")
        return {"runs": [{"case": planned, "status": "PASS", "reason": "", "steps_checked": 4}]}

    monkeypatch.setattr(planned_run, "run", finish_plan)
    args = cli.build_parser().parse_args(["dispatch", "--plan", "--skip-knowledge", "--ws", session.ws, "--session", session.id])
    result, output = cli.cmd_dispatch(args)
    assert result["planned_runs"][0]["case"] == planned
    assert {worker["case"] for worker in result["workers"]} == {row["id"] for row in document["cases"]} - {planned}
    assert "Shared browser" in output and "worker " in output


def test_an_unsuccessful_native_attempt_is_not_repeated_by_automatic_dispatch(session, ws):
    _, first = confirmed_plan(session, ws)
    case = first["id"]
    attempt = session.begin_attempt(case)
    events.append(session.dir, "attempt_finished", case=case, attempt=attempt, status="BLOCKED",
                  reason="Screen not supported", runner="planned")
    decision = dispatch.plan(session, skip_knowledge=True)
    assert [worker["case"] for worker in decision["workers"]] == [case]


def test_import_plan_needs_a_registered_name_and_the_preview_from_this_run():
    upload = step(1, "product_import.prepare", "csv", reference="products.csv", placeholder="valid_name")
    reject = step(2, "product_import.expect_rejected", "reject", preview={"$step": "csv"}, field="name", row=2)
    case_plan.validate([upload, reject])
    with pytest.raises(ValueError, match="earlier import_preview"):
        case_plan.validate([reject, upload])
    upload["operation"]["args"]["reference"] = "../products.csv"
    with pytest.raises(ValueError, match="must be csv"):
        case_plan.validate([upload, reject])
