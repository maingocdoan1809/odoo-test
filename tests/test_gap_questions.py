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
