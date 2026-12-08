from oqa import analyze


def _item(*questions):
    return {"verdict": "ready", "questions": list(questions)}


def test_gap_question_quotes_the_testcase_and_reaches_the_dashboard():
    raw = {"steps": "1. Apply the discount to the order", "expected": "The total is lower"}
    item = _item({"question": "Is the discount applied before or after tax?", "source": "gap", "ref": "BD searched: none",
                  "quote": "Apply the discount to the order"})
    analyze.check(item, raw, [], [], generated=True)
    assert item["verdict"] == "needs_info" and item["questions"] == ["Is the discount applied before or after tax?"]
    assert "dropped_questions" not in item


def test_questions_without_a_findable_quote_are_dropped_and_reported():
    raw = {"steps": "1. Apply the discount"}
    item = _item({"question": "Q1?", "source": "gap", "quote": "words that are not there"}, "Which RPC?",
                 {"question": "Q2?", "source": "testcase", "quote": "Apply the discount"})
    analyze.check(item, raw, [], [], generated=True)
    assert item["verdict"] == "needs_info" and item["questions"] == ["Q2?"]          # a quote found in the testcase is enough
    assert [d["question"] for d in item["dropped_questions"]] == ["Q1?", "Which RPC?"]
    assert "not in the testcase" in item["dropped_questions"][0]["reason"]


def test_a_coordinated_session_never_starts_another_ai_cli():
    import pytest
    from oqa import OqaError, store, workspace
    workspace.save("w", {"envs": {"main": {"url": "http://x", "db": "d"}}})
    sid = store.new_session("w", "x.xlsx", {"mode": "coordinator"})
    with pytest.raises(OqaError, match="never starts another AI CLI"):
        store.ask_agent(sid, lambda role, prompt, **kw: "x", "analyze", "hi")
    other = store.new_session("w", "x.xlsx", {})
    assert store.ask_agent(other, lambda role, prompt, **kw: "ok", "analyze", "hi") == "ok"
    mailbox_like = type("Box", (), {"kept": True, "__call__": lambda self, role, prompt, **kw: "answer"})()
    assert store.ask_agent(sid, mailbox_like, "write", "hi") == "answer"
