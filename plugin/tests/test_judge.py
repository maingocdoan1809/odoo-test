"""The one road to a verdict: raw result -> view pack -> two judges -> verdict.py. Driven through run_group with a fake browser whose
page draws the stamp the way the real one does; the "judges" read the stamp from the page and answer through the same functions the CLI uses."""
import types
from pathlib import Path

import openpyxl
import pytest
from PIL import Image

from oqa import OqaError, store, workspace
from oqa.run import batch, judge, repair
from oqa.run import judge_pack as jp

ELEMENTS = [
    {"id": "#1", "tag": "div", "x": 0, "y": 46, "w": 1920, "h": 60, "text": "新規 自動レポート 新規", "cls": "o_control_panel", "name": "", "role": "",
     "label": "", "icon": "", "disabled": False, "parent": "", "style": {}},
    {"id": "#2", "tag": "button", "x": 16, "y": 57, "w": 50, "h": 33, "text": "新規", "cls": "o_form_button_create", "name": "", "role": "",
     "label": "", "icon": "", "disabled": False, "parent": "#1", "style": {}},
    {"id": "#3", "tag": "button", "x": 158, "y": 74, "w": 16, "h": 16, "text": "", "cls": "o_form_button_save", "name": "", "role": "",
     "label": "Save", "icon": "fa fa-floppy-o", "disabled": False, "parent": "#1", "style": {}},
    {"id": "#4", "tag": "a", "x": 70, "y": 54, "w": 78, "h": 16, "text": "自動レポート", "cls": "", "name": "", "role": "", "label": "", "icon": "",
     "disabled": False, "parent": "#1", "style": {}},
]
POINT = "Icon Save hình đĩa; breadcrumb có 自動レポート"
GOOD_SCRIPT = 'def test(o, data):\n    with o.step(1, "Open"):\n        o.expect_visible(view="form")\n'


class FakePage:
    """Answers the three scripts of judge_pack the way the browser does and keeps the stamp, like the picture would show it."""

    def __init__(self, broken=False):
        self.code, self.stamps, self.broken = None, {}, broken
        self.url = "http://x/odoo/new"

    def goto(self, *a, **k):
        pass

    def evaluate(self, js, arg=None):
        if self.broken:
            raise RuntimeError("Target closed")
        if js is jp.ELEMENTS_JS:
            return {"url": self.url, "viewport": [1920, 1080], "elements": ELEMENTS, "text": "新規 自動レポート 新規"}
        if js is jp.STAMP_ON_JS:
            self.code = arg
        return None

    def screenshot(self, path):
        Image.new("RGB", (8, 8)).save(path)
        self.stamps[Path(path).stem.removeprefix("view_")] = self.code


class FakeLive:
    page = None
    verdict = "FAIL"

    def __init__(self, ws, env, profile, out, **kw):
        self.page = FakeLive.page = FakePage()
        self._env = {"url": "http://x"}
        self.o = types.SimpleNamespace(step_progress=None)
        self.step_progress = None
        self.rpc = types.SimpleNamespace(version=[19, 0], call=lambda *a, **k: [{"name": "base", "latest_version": "19.0.1"}])

    def bind_case(self, case, plan, out):
        self.case = case

    def run(self, script):
        self.o.step_progress({"n": 1, "status": "RUNNING"})
        self.o.step_progress({"n": 1, "status": "PASS", "evidence": [], "seconds": 0.1})
        png = Path(script).parent / f"{self.case}-after.png"
        Image.new("RGB", (4, 4)).save(png)
        ev = [{"path": str(png), "phase": "after", "caption": "Breadcrumb: expected ['自動レポート'], got ['自動レポート']", "ok": True, "framed": True,
               "at": "auto.report.settings form"}]
        failed = FakeLive.verdict != "PASS"
        return {"case": self.case, "verdict": FakeLive.verdict, "error": ("ExpectFailed: Icon Save: expected 1, got 0" if failed else ""),
                "steps": [{"n": 1, "status": "FAIL" if failed else "PASS", "evidence": ev}]}

    def close(self, **kw):
        pass


def _session(tmp_path, ids=("C1",), judged=True):
    store.init()
    tmp_path.mkdir(parents=True, exist_ok=True)
    wb = openpyxl.Workbook()
    wb.active.title = "Testcases"
    wb.active.append(["ID", "Title"])
    for i in ids:
        wb.active.append([i, f"title {i}"])
    wb.save(tmp_path / "wb.xlsx")
    sid = store.new_session("w", str(tmp_path / "wb.xlsx"), {"judge": True} if judged else {})
    store.add_cases(sid, [{"id": i, "sheet": "Testcases", "row": n, "rows": [n], "title": f"title {i}", "steps": "", "expected": ""}
                          for n, i in enumerate(ids, 2)])
    for i in ids:
        (tmp_path / f"{i}.py").write_text(GOOD_SCRIPT, encoding="utf-8")
        store.update_case(sid, i, selected=1, analysis={"profile": "admin", "steps": [
            {"n": 1, "points": [POINT], "oracle": {"source": "testcase", "ref": "テストケース!K69"}}]})
    return sid


def _run(tmp_path, monkeypatch, verdict, ids=("C1",), judged=True):
    monkeypatch.setattr(batch, "Live", FakeLive)
    monkeypatch.setattr(batch.report, "write", lambda sid: None)
    FakeLive.verdict = verdict
    sid = _session(tmp_path, ids, judged)
    batch.run_session(sid, scripts=str(tmp_path), out=None)
    return sid


def _answer(sid, cid, role, holds=("yes", "yes"), refs=(("#3",), ("#4",)), stamp=None, block=None, **extra):
    """What a judge writes after opening its picture: the stamp of its own role, a holds + refs for each claim."""
    stamp = stamp or FakeLive.page.stamps[role]
    if block:
        return {"role": role, "stamp": stamp, "block": block, "block_why": "the screen shows it", "block_refs": ["#1"]}
    claims = jp.claims_for(store.case(sid, cid), store.case(sid, cid)["result"])
    return {"role": role, "stamp": stamp, "claims": [{"id": c["id"], "holds": holds[i], "refs": list(refs[i]), "why": "seen on the screen", **extra}
                                                     for i, c in enumerate(claims)]}


def _both(sid, cid="C1", **kw):
    """The author and the verifier answer the same way."""
    first = judge.submit(sid, cid, "author", "agent-a", _answer(sid, cid, "author", **kw))
    return first, judge.submit(sid, cid, "verifier", "agent-b", _answer(sid, cid, "verifier", **kw))


def test_a_raw_result_is_not_a_verdict_until_the_judges_decide(tmp_path, monkeypatch):
    sid = _run(tmp_path, monkeypatch, "FAIL")
    case = store.case(sid, "C1")
    assert judge.pending(sid) == {"C1": {"raw": "RED", "round": 1, "answered": [], "waiting_for": ["author", "verifier"]}}
    assert case["result"]["judge"]["state"] == "pending" and "triage" not in case["result"]
    assert batch.pending_triage(sid) == {} and batch.finish_if_ready(sid) is False
    assert repair.queue(sid) == []                       # nobody repairs a raw result before the judges say it is a script problem
    pack = jp.claims_for(case, case["result"])
    assert [c["id"] for c in pack] == ["S1.1", "S1.2"] and pack[0]["source"] == "テストケース!K69"


def test_the_pack_holds_two_stamped_pictures_and_only_hashes_of_the_stamps(tmp_path, monkeypatch):
    sid = _run(tmp_path, monkeypatch, "FAIL")
    folder = Path(store.case(sid, "C1")["result"]["judge"]["folder"])
    text = (folder / "pack.json").read_text(encoding="utf-8")
    codes = FakeLive.page.stamps
    assert set(codes) == {"author", "verifier"} and codes["author"] != codes["verifier"]
    assert all(len(c) == 6 and c not in text for c in codes.values())            # the code is in the picture only
    assert (folder / "view_author.png").is_file() and (folder / "view_verifier.png").is_file() and (folder / "elements.json").is_file()


def test_the_verifier_sees_neither_the_raw_verdict_nor_the_error(tmp_path, monkeypatch):
    sid = _run(tmp_path, monkeypatch, "FAIL")
    author, verifier = judge.render(sid, "C1", "author"), judge.render(sid, "C1", "verifier")
    assert "Icon Save: expected 1, got 0" in author and "RUN says RED" in author
    head = verifier.split("ELEMENTS")[0]
    assert "expected 1, got 0" not in verifier and "RUN says" not in verifier and "RED" not in head and "ExpectFailed" not in verifier
    assert "view_verifier.png" in verifier and "view_author.png" not in verifier and "#3 button.o_form_button_save" in verifier


def test_case_57_the_script_failed_but_both_judges_see_the_icon_so_it_goes_to_repair(tmp_path, monkeypatch):
    sid = _run(tmp_path, monkeypatch, "FAIL")
    first, done = _both(sid)
    assert first["accepted"] and "waiting for the verifier" in first["then"]
    assert done["outcome"] == "SCRIPT" and done["verdict"] == "BLOCKED"
    case = store.case(sid, "C1")
    assert case["verdict"] == "BLOCKED" and case["result"]["error_class"] == "SCRIPT" and case["result"]["raw_verdict"] == "FAIL"
    assert "Judged SCRIPT" in case["result"]["error"] and "Icon Save: expected 1, got 0" in case["result"]["error"]
    assert [i["case"] for i in repair.queue(sid)] == ["C1"]


def test_a_fail_needs_both_judges_to_see_the_screen_contradict_a_sourced_claim(tmp_path, monkeypatch):
    sid = _run(tmp_path, monkeypatch, "FAIL")
    _, done = _both(sid, holds=("no", "yes"))               # S1.1 violated, S1.2 satisfied
    assert done["outcome"] == "FAIL" and done["verdict"] == "FAIL"
    result = store.case(sid, "C1")["result"]
    assert result["error_class"] == "PRODUCT" and result["triage"]["status"] == "done" and result["triage"]["bd_ref"] == "テストケース!K69"
    assert batch.pending_triage(sid) == {} and repair.queue(sid) == []              # a product FAIL is not repaired by editing


def test_a_fail_without_a_source_in_the_approved_text_is_undetermined(tmp_path, monkeypatch):
    monkeypatch.setattr(batch, "Live", FakeLive)
    monkeypatch.setattr(batch.report, "write", lambda sid: None)
    FakeLive.verdict = "FAIL"
    sid = _session(tmp_path)
    store.update_case(sid, "C1", analysis={"profile": "admin", "steps": [{"n": 1, "points": [POINT]}]})      # no oracle ref
    batch.run_session(sid, scripts=str(tmp_path), out=None)
    _, done = _both(sid, holds=("no", "no"))
    assert done["outcome"] == "UNDETERMINED" and "source" in done["reason"]
    assert store.case(sid, "C1")["result"]["error_class"] == "UNDETERMINED"


def test_a_green_run_is_a_pass_only_when_both_judges_see_every_claim(tmp_path, monkeypatch):
    sid = _run(tmp_path, monkeypatch, "PASS")
    _, done = _both(sid)
    assert done["outcome"] == "PASS" and store.case(sid, "C1")["verdict"] == "PASS"
    assert judge.pending(sid) == {}


def test_a_green_run_that_the_screen_contradicts_is_a_script_problem(tmp_path, monkeypatch):
    sid = _run(tmp_path, monkeypatch, "PASS")
    _, done = _both(sid, holds=("no", "no"))
    assert done["outcome"] == "SCRIPT" and store.case(sid, "C1")["verdict"] == "BLOCKED"


def test_a_disagreement_gets_one_more_round_then_stays_undetermined(tmp_path, monkeypatch):
    sid = _run(tmp_path, monkeypatch, "PASS")
    judge.submit(sid, "C1", "author", "agent-a", _answer(sid, "C1", "author"))
    again = judge.submit(sid, "C1", "verifier", "agent-b", _answer(sid, "C1", "verifier", holds=("yes", "no")))
    assert again["outcome"] == "AGAIN" and "S1.2" in again["reason"] and "#4" in again["measured"]
    assert judge.pending(sid)["C1"]["round"] == 2 and "PREVIOUS ROUND" in judge.render(sid, "C1", "author")
    judge.submit(sid, "C1", "author", "agent-a", _answer(sid, "C1", "author"))
    end = judge.submit(sid, "C1", "verifier", "agent-b", _answer(sid, "C1", "verifier", holds=("yes", "no")))
    assert end["outcome"] == "UNDETERMINED"
    result = store.case(sid, "C1")["result"]
    assert store.case(sid, "C1")["verdict"] == "BLOCKED" and result["error_class"] == "UNDETERMINED" and repair.queue(sid) == []


def test_two_judges_pointing_at_different_places_do_not_agree(tmp_path, monkeypatch):
    sid = _run(tmp_path, monkeypatch, "PASS")
    judge.submit(sid, "C1", "author", "agent-a", _answer(sid, "C1", "author", refs=(("#3",), ("#4",))))
    out = judge.submit(sid, "C1", "verifier", "agent-b", _answer(sid, "C1", "verifier", refs=(("#4",), ("#2",))))
    assert out["outcome"] == "AGAIN" and "S1.1" in out["reason"]


@pytest.mark.parametrize("mutate,message", [
    (lambda a: a.update(stamp="ZZZZZZ"), "stamp"),
    (lambda a: a.update(role="verifier"), '"role" must be'),
    (lambda a: a["claims"].pop(), "S1.2 is not answered"),
    (lambda a: a["claims"][0].update(refs=["#99"]), "#99 is not an element"),
    (lambda a: a["claims"][0].update(refs=[]), "at least one #N"),
    (lambda a: a["claims"][0].update(why="ok"), "why must say"),
    (lambda a: a["claims"][0].update(holds="maybe"), "holds must be"),
    (lambda a: a["claims"][0].update(quote="a text that is not on the page"), "quote is not visible text"),
    (lambda a: a["claims"][0].update(refs=None, evidence="C1-nope.png", quote="x"), "evidence must be one of the pictures"),
])
def test_an_answer_that_cannot_be_checked_is_refused(tmp_path, monkeypatch, mutate, message):
    sid = _run(tmp_path, monkeypatch, "FAIL")
    answers = _answer(sid, "C1", "author")
    mutate(answers)
    res = judge.submit(sid, "C1", "author", "agent-a", answers)
    assert res["accepted"] is False and any(message in e for e in res["errors"])
    assert judge.pending(sid)["C1"]["answered"] == []                                 # a refused answer is not recorded


def test_the_stamp_of_the_other_role_is_not_accepted(tmp_path, monkeypatch):
    sid = _run(tmp_path, monkeypatch, "FAIL")
    res = judge.submit(sid, "C1", "verifier", "agent-b", _answer(sid, "C1", "verifier", stamp=FakeLive.page.stamps["author"]))
    assert res["accepted"] is False and any("stamp" in e for e in res["errors"])


def test_a_quote_of_visible_text_and_an_evidence_picture_are_accepted(tmp_path, monkeypatch):
    sid = _run(tmp_path, monkeypatch, "PASS")
    case = store.case(sid, "C1")
    shot = jp.claims_for(case, case["result"])[0]["evidence"][0]["path"]
    a = _answer(sid, "C1", "author")
    a["claims"][0].update(quote="自動レポート")
    a["claims"][1].update(refs=None, evidence=shot, quote="Breadcrumb")
    del a["claims"][1]["refs"]
    assert judge.submit(sid, "C1", "author", "agent-a", a)["accepted"] is True


def test_the_verifier_must_be_another_agent(tmp_path, monkeypatch):
    sid = _run(tmp_path, monkeypatch, "FAIL")
    judge.submit(sid, "C1", "author", "agent-a", _answer(sid, "C1", "author"))
    res = judge.submit(sid, "C1", "verifier", "agent-a", _answer(sid, "C1", "verifier"))
    assert res["accepted"] is False and any("two different agents" in e for e in res["errors"])
    with pytest.raises(OqaError, match="--agent is required"):
        judge.submit(sid, "C1", "verifier", " ", _answer(sid, "C1", "verifier"))


def test_a_judged_case_is_not_answered_again(tmp_path, monkeypatch):
    sid = _run(tmp_path, monkeypatch, "PASS")
    _both(sid)
    with pytest.raises(OqaError, match="already judged"):
        judge.submit(sid, "C1", "author", "agent-a", _answer(sid, "C1", "author"))


def test_the_old_doors_are_shut_in_a_judged_session(tmp_path, monkeypatch):
    sid = _run(tmp_path, monkeypatch, "FAIL")
    with pytest.raises(OqaError, match="closed in this session"):
        batch.settle_triage(sid, "C1", "script", "the screen shows it")
    with pytest.raises(OqaError, match="closed in this session"):
        batch.settle_review(sid, "C1", "APPROVE")


def test_a_blocked_run_is_judged_on_whether_the_block_is_real(tmp_path, monkeypatch):
    sid = _run(tmp_path, monkeypatch, "BLOCKED")
    assert judge.pending(sid)["C1"]["raw"] == "BLOCKED_RAW" and "Does the screen confirm the block is real" in judge.render(sid, "C1", "verifier")
    judge.submit(sid, "C1", "author", "agent-a", _answer(sid, "C1", "author", block="confirmed"))
    done = judge.submit(sid, "C1", "verifier", "agent-b", _answer(sid, "C1", "verifier", block="confirmed"))
    assert done["outcome"] == "BLOCKED" and store.case(sid, "C1")["verdict"] == "BLOCKED"


def test_a_block_the_screen_refutes_goes_back_to_the_script(tmp_path, monkeypatch):
    sid = _run(tmp_path, monkeypatch, "BLOCKED")
    judge.submit(sid, "C1", "author", "agent-a", _answer(sid, "C1", "author", block="refuted"))
    done = judge.submit(sid, "C1", "verifier", "agent-b", _answer(sid, "C1", "verifier", block="refuted"))
    assert done["outcome"] == "SCRIPT" and store.case(sid, "C1")["result"]["error_class"] == "SCRIPT"


def test_a_screen_nobody_could_capture_is_undetermined_not_guessed(tmp_path, monkeypatch):
    class Dead(FakeLive):
        def __init__(self, *a, **k):
            super().__init__(*a, **k)
            self.page.broken = True
    monkeypatch.setattr(batch, "Live", Dead)
    monkeypatch.setattr(batch.report, "write", lambda sid: None)
    FakeLive.verdict = "PASS"
    sid = _session(tmp_path)
    batch.run_session(sid, scripts=str(tmp_path), out=None)
    case = store.case(sid, "C1")
    assert case["verdict"] == "BLOCKED" and case["result"]["error_class"] == "UNDETERMINED" and "could not be captured" in case["result"]["error"]
    assert judge.pending(sid) == {}


def test_a_judged_result_is_rerun_only_on_the_users_word(tmp_path, monkeypatch):
    from oqa import session_cmds
    sid = _run(tmp_path, monkeypatch, "PASS")
    _, done = _both(sid, holds=("no", "no"), refs=(("#3",), ("#4",)))
    assert done["outcome"] == "SCRIPT"                        # a script problem may be requeued by the repair loop
    sid2 = _run(tmp_path / "y", monkeypatch, "FAIL")
    _both(sid2, holds=("no", "no"))
    assert store.case(sid2, "C1")["verdict"] == "FAIL"
    args = types.SimpleNamespace(session=sid2, ids=None, keep_evidence=True, user_said="")
    session_cmds._requeue(args)
    assert store.case(sid2, "C1")["verdict"] == "FAIL"        # kept: only the user's words reopen a judged FAIL
    args.user_said = "chạy lại, đã sửa lỗi"
    session_cmds._requeue(args)
    assert store.case(sid2, "C1")["verdict"] is None


def test_a_session_without_judges_keeps_the_old_flow(tmp_path, monkeypatch):
    sid = _run(tmp_path, monkeypatch, "FAIL", judged=False)
    assert "judge" not in store.case(sid, "C1")["result"] and batch.pending_triage(sid) == {"C1": "ExpectFailed: Icon Save: expected 1, got 0"}
    with pytest.raises(OqaError, match="not started with judges"):
        judge.submit(sid, "C1", "author", "agent-a", {})


# ---- the capture itself, in a real Chromium -------------------------------------------------------------------------------------------
from tests.test_form_browser import page  # noqa: E402,F401  (the fixture that starts a headless browser, or skips the test)

HEADER = """<body style="margin:0"><style>i.fa{display:inline-block;width:16px;height:16px}</style><div class="o_control_panel"><button class="btn o_form_button_create">新規</button>
 <ol class="o_breadcrumb"><li><a href="#">自動レポート</a></li><li class="active">新規</li></ol>
 <span class="o_form_button_save btn" title="Save"><i class="fa fa-floppy-o"></i></span>
 <span class="o_form_button_cancel btn" title="Discard"><i class="fa fa-times"></i></span>
 <button style="display:none" class="hidden_btn">Hidden</button></div></body>"""


def test_capture_numbers_the_visible_elements_and_draws_a_stamp_only_on_the_picture(page, tmp_path):
    page.set_content(HEADER)
    pack = jp.capture(page, tmp_path / "pack")
    els = {e["id"]: e for e in pack["elements"]}
    save = next(e for e in els.values() if "o_form_button_save" in e["cls"])
    assert "fa-floppy-o" in save["icon"] and save["label"] == "Save" and save["w"] > 0       # the icon the judge points at is measured
    assert any(e["text"] == "自動レポート" and e["tag"] == "a" for e in els.values())
    assert not any(e["text"] == "Hidden" for e in els.values())                               # what is not visible is not on the list
    assert page.evaluate("() => !document.getElementById('__oqa_stamp')")                      # the stamp is gone from the page
    for role in jp.ROLES:
        img = Image.open(pack["roles"][role]["image"]).convert("RGB")
        w, h = img.size
        corner = [img.getpixel((x, y)) for x in range(w - 140, w - 8) for y in range(h - 44, h - 8)]
        assert sum(1 for r, g, b in corner if r > 200 and g > 200 and b < 80) > 40            # yellow stamp text on black at the corner
    assert Image.open(pack["roles"]["author"]["image"]).tobytes() != Image.open(pack["roles"]["verifier"]["image"]).tobytes()


def test_claims_come_from_the_approved_quote_not_from_the_analysis_paraphrase():
    case = {"id": "58", "analysis": {"steps": [{"n": 1, "expected": "Dùng ảnh image7 để kiểm thứ tự các nút. Áp dụng ma trận 5.2.",
                                                "points": ["Dùng ảnh image7 để kiểm thứ tự các nút. Áp dụng ma trận 5.2."],
                                                "oracle": {"ref": "K70", "quote": "Từ trái sang phải: nút [新規]; breadcrumb [自動レポート] ở trên; sau đó icon [⚙], icon Save"}}]},
            "raw": {"expected": "ignored"}}
    claims = jp.claims_for(case, {"steps": []})
    assert [c["text"] for c in claims] == ["Từ trái sang phải: nút [新規]", "breadcrumb [自動レポート] ở trên", "sau đó icon [⚙], icon Save"]
    assert {c["source"] for c in claims} == {"K70"}
    no_quote = {"id": "9", "analysis": {"steps": [{"n": 1, "points": ["Field A hiển thị; Field B ẩn"]}]}, "raw": {}}
    assert [c["text"] for c in jp.claims_for(no_quote, {})] == ["Field A hiển thị", "Field B ẩn"]


class LangRpc:
    uid = 2

    def __init__(self, lang):
        self.lang = lang

    def call(self, model, method, args=None, kwargs=None, write=False):
        assert (model, method) == ("res.users", "read")
        return [{"lang": self.lang}]


def _lang_case(tmp_path, monkeypatch, live_lang, accepted=False):
    monkeypatch.setattr(batch, "Live", FakeLive)
    monkeypatch.setattr(batch.report, "write", lambda sid: None)
    monkeypatch.setattr(batch, "rpc_for", lambda *a, **k: LangRpc(live_lang))
    workspace.save("w", {"envs": {"main": {"url": "http://x", "db": "d"}}})
    FakeLive.verdict = "FAIL"
    sid = _session(tmp_path)
    case = store.case(sid, "C1")
    store.update_case(sid, "C1", analysis={**case["analysis"], "lang": "ja_JP"})
    store.event(sid, "lang_checked", data={"live_lang": live_lang, "target_lang": "ja_JP", "mismatch": accepted, "accepted": accepted})
    batch.run_session(sid, scripts=str(tmp_path), out=None)
    return sid


def test_a_language_changed_after_env_check_blocks_the_case_before_it_runs(tmp_path, monkeypatch):
    sid = _lang_case(tmp_path, monkeypatch, "en_US")
    case = store.case(sid, "C1")
    assert case["verdict"] == "BLOCKED" and case["result"]["error_class"] == "ENV" and "en_US" in case["result"]["error"]
    assert judge.pending(sid) == {} and repair.queue(sid) == []          # an environment block: no judges, not repaired by editing the script


def test_a_matching_or_accepted_language_does_not_block(tmp_path, monkeypatch):
    sid = _lang_case(tmp_path / "ok", monkeypatch, "ja_JP")
    assert judge.pending(sid) and store.case(sid, "C1")["result"]["judge"]["state"] == "pending"
    sid2 = _lang_case(tmp_path / "accepted", monkeypatch, "en_US", accepted=True)
    assert judge.pending(sid2)                                            # the user accepted en_US for these cases


# ---- calibrate: controls with a false claim, measured and kept out of the results ---------------------------------------------------------
import random  # noqa: E402
import re  # noqa: E402

from oqa.run import calibrate  # noqa: E402


def _ctl(sid, cid, role, holds, agent):
    """Answer a control: `holds` maps claim id -> holds; every claim points at an element of the page."""
    pack = judge.load_pack(sid, cid)[2]
    claims = [{"id": c["id"], "holds": holds.get(c["id"], "yes"), "refs": ["#1"], "why": "looked at the screen"} for c in pack["claims"]]
    return judge.submit(sid, cid, role, agent, {"role": role, "stamp": FakeLive.page.stamps[role], "claims": claims})


def _judged_pass(tmp_path, monkeypatch):
    sid = _run(tmp_path, monkeypatch, "PASS")
    _both(sid)
    return sid


def test_mutate_makes_a_claim_that_is_on_no_page():
    rng = random.Random(1)
    page = "新規 自動レポート 承認 印刷 Approve Print"
    a = calibrate.mutate("Từ trái sang phải: nút [新規]; breadcrumb [自動レポート]", rng, page)
    label = a.split("[")[1].split("]")[0]
    assert "[新規]" not in a and "[自動レポート]" in a and label in calibrate.LABELS and jp.norm(label) not in jp.norm(page)
    b = calibrate.mutate("Không có icon", rng, page)
    assert b.startswith("Hiển thị mục [") and "Không có icon" not in b
    every = " ".join(calibrate.LABELS)
    assert "[ZQ" in calibrate.mutate("nút [新規]", rng, every)         # no plausible label is free: an impossible one


def test_a_control_does_not_look_like_one():
    rng = random.Random(2)
    assert calibrate._fake_id("57", {"57"}, rng).isdigit() and calibrate._fake_id("57", {"57"}, rng) != "57"
    assert re.fullmatch(r"AL\d+", calibrate._fake_id("AL01", {"AL01"}, rng))


def test_a_control_needs_a_case_judged_pass(tmp_path, monkeypatch):
    sid = _run(tmp_path, monkeypatch, "FAIL")
    with pytest.raises(OqaError, match="nothing to build a control from"):
        calibrate.create(sid, 1)


def test_a_control_waits_among_the_cases_but_is_kept_out_of_results(tmp_path, monkeypatch):
    sid = _judged_pass(tmp_path, monkeypatch)
    (made,) = calibrate.create(sid, 1, seed=3)
    cid = made["control"]
    ctl = store.case(sid, cid)
    assert made["source"] == "C1" and ctl["selected"] == 0 and cid in judge.pending(sid)
    pack = judge.load_pack(sid, cid)[2]
    claim = next(c for c in pack["claims"] if c["id"] == ctl["result"]["judge"]["control"]["claim"])
    assert "control" not in "/".join(Path(pack["roles"]["author"]["image"]).parts[-3:]) and cid != "C1"
    image = Path(pack["roles"]["author"]["image"])
    assert image.parts[-4:-1] == (cid, "judge", "a1") and image.is_file()                 # in the control's own case folder, like a real case
    summary = batch.summary(sid)
    assert summary["counts"] == {"PASS": 1} and cid not in str(summary["failures"]) and repair.queue(sid) == []
    assert batch.finish_if_ready(sid) is False                        # the session does not close before the controls are judged


def test_judges_that_say_no_to_the_false_claim_are_caught_right(tmp_path, monkeypatch):
    sid = _judged_pass(tmp_path, monkeypatch)
    (made,) = calibrate.create(sid, 1, seed=3)
    cid = made["control"]
    claim = store.case(sid, cid)["result"]["judge"]["control"]["claim"]
    _ctl(sid, cid, "author", {claim: "no"}, "agent-a")
    done = _ctl(sid, cid, "verifier", {claim: "no"}, "agent-b")
    assert done["control"] == "caught" and done["reopened"] == []
    assert store.case(sid, "C1")["result"]["judge"]["state"] == "done"              # nothing reopened
    assert calibrate.report(sid) == {"controls": 1, "caught": 1, "missed": 0, "undecided": 0, "waiting": 0,
                                     "agents": {"agent-a": {"right": 1, "wrong": 0, "unclear": 0}, "agent-b": {"right": 1, "wrong": 0, "unclear": 0}}}
    assert judge.pending(sid) == {} and batch.summary(sid)["calibration"]["caught"] == 1


def test_a_judge_that_approves_the_false_claim_loses_its_approvals(tmp_path, monkeypatch):
    sid = _judged_pass(tmp_path, monkeypatch)
    (made,) = calibrate.create(sid, 1, seed=3)
    cid = made["control"]
    claim = store.case(sid, cid)["result"]["judge"]["control"]["claim"]
    for _ in range(2):                                           # author says yes to a claim that cannot hold: the judges stay apart for 2 rounds
        _ctl(sid, cid, "author", {claim: "yes"}, "agent-a")
        out = _ctl(sid, cid, "verifier", {claim: "no"}, "agent-b")
    assert out["control"] == "undecided" and out["reopened"] == ["C1"] and out["by_agent"] == {"agent-a": "yes", "agent-b": "no"}
    case = store.case(sid, "C1")
    assert case["result"]["judge"]["state"] == "pending" and case["result"]["judge"]["exclude"] == ["agent-a"] and case["verdict"] == "PASS"
    assert batch.finish_if_ready(sid) is False and "C1" in judge.pending(sid)
    refused = judge.submit(sid, "C1", "author", "agent-a", _answer(sid, "C1", "author"))
    assert refused["accepted"] is False and any("may not answer this case again" in e for e in refused["errors"])
    judge.submit(sid, "C1", "author", "agent-c", _answer(sid, "C1", "author"))                 # another agent judges it again
    again = judge.submit(sid, "C1", "verifier", "agent-b", _answer(sid, "C1", "verifier"))
    assert again["outcome"] == "PASS" and store.case(sid, "C1")["result"]["judge"]["history"]


def test_fail_evidence_is_kept_verifier_hides_caption_and_visual_quote_is_accepted(tmp_path, monkeypatch):
    class FailShotLive(FakeLive):
        def run(self, script):
            png = Path(script).parent / f"{self.case}-fail.png"
            Image.new("RGB", (4, 4)).save(png)
            ev = [{"path": str(png), "phase": None, "caption": "FAIL: Icon Save: expected 1, got 0", "ok": False, "framed": True,
                   "at": "auto.report.settings form"}]
            return {"case": self.case, "verdict": "FAIL", "error": "ExpectFailed: Icon Save: expected 1, got 0",
                    "steps": [{"n": 1, "status": "FAIL", "evidence": ev}]}

    monkeypatch.setattr(batch, "Live", FailShotLive)
    monkeypatch.setattr(batch.report, "write", lambda sid: None)
    sid = _session(tmp_path)
    batch.run_session(sid, scripts=str(tmp_path), out=None)
    case = store.case(sid, "C1")
    claims = jp.claims_for(case, case["result"])
    assert len(claims[0]["evidence"]) == 1 and claims[0]["evidence"][0]["path"].endswith("C1-fail.png")
    verifier = judge.render(sid, "C1", "verifier")
    assert "C1-fail.png" in verifier and "expected 1, got 0" not in verifier and "FAIL:" not in verifier
    author = judge.render(sid, "C1", "author")
    assert "FAIL: Icon Save: expected 1, got 0" in author
    shot = claims[0]["evidence"][0]["path"]
    ans = _answer(sid, "C1", "verifier")
    ans["claims"][1].update(evidence=shot, quote="Actual text seen in screenshot")
    del ans["claims"][1]["refs"]
    assert judge.submit(sid, "C1", "verifier", "agent-b", ans)["accepted"] is True
    bad = _answer(sid, "C1", "author")
    bad["claims"][1].update(evidence=shot, quote="x")
    del bad["claims"][1]["refs"]
    res = judge.submit(sid, "C1", "author", "agent-a", bad)
    assert res["accepted"] is False and any("quote the text" in e for e in res["errors"])


def test_mutate_turns_negative_bracket_claims_into_positive_false_requirements():
    rng = random.Random(7)
    page = "新規 自動レポート"
    for text in (
        "Nút [Approve] bị ẩn không hiển thị",
        "Button [Delete] must not be visible",
        "ボタン [削除] が非表示になる",
    ):
        assert calibrate.is_negative_claim(text)
        mutated = calibrate.mutate(text, rng, page)
        assert mutated.startswith("Hiển thị mục [")
        assert "không hiển thị" not in mutated and "must not" not in mutated and "非表示" not in mutated

