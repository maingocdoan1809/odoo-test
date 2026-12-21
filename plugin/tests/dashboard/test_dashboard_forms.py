"""Dashboard: answers, conflict choices and PASS confirmation live inside the case; no window prompt."""
import threading

import pytest
from playwright.sync_api import expect

from oqa import store
from oqa.web import server
from tests.conftest import _session
from tests.forms.test_form_browser import page  # noqa: F401  (a real browser, skipped without one)


def _serve():
    srv, url = server.serve(0, open_browser=False)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    return srv, url


def test_questions_and_conflicts_are_answered_in_the_case(tmp_path, page):
    sid = _session(tmp_path)
    store.update_case(sid, "C1", analysis={"verdict": "needs_info", "steps": [{"n": 1, "action": "Open"}], "questions": ["Which limit?"],
                                           "conflicts": [{"step": 1, "testcase": "14.0", "bd": "14", "ref": "BD p.3"}]}, status="REVIEW")
    store.set_phase(sid, "REVIEW")
    srv, url = _serve()
    try:
        dialogs = []
        page.on("dialog", lambda d: (dialogs.append(d.message), d.dismiss()))
        page.goto(f"{url}?session={sid}&ws=w")
        page.locator(".case-row").first.click()
        with page.expect_response(lambda response: response.url.endswith("/api/review")) as decision:
            page.get_by_label("Theo BD: 14", exact=False).check()
        assert decision.value.ok
        page.wait_for_function(
            """() => S.state.cases.find(c => c.id === "C1")?.analysis?.decisions?.["0"] === "bd" """
        )
        page.get_by_label("Which limit?").fill("14 days")
        with page.expect_response(lambda response: response.url.endswith("/api/review")) as saved:
            page.get_by_role("button", name="Lưu câu trả lời").click()
        assert saved.value.ok
        a = store.case(sid, "C1")["analysis"]
        assert a["answers"] == {"Which limit?": "14 days"} and a["decisions"] == {"0": "bd"} and not dialogs
    finally:
        srv.shutdown()


def test_flagged_pass_is_confirmed_in_the_case_with_filters(tmp_path, page):
    sid = _session(tmp_path)
    store.update_case(sid, "C1", analysis={"verdict": "ready", "steps": [{"n": 1, "action": "Open"}]})
    store.finish_case(sid, "C1", {"verdict": "PASS", "steps": [], "review_flags": ["uses_free(1)", "unsourced_expected"]}, None, 1)
    store.set_phase(sid, "RUN")
    srv, url = _serve()
    try:
        dialogs = []
        page.on("dialog", lambda d: (dialogs.append(d.message), d.dismiss()))
        page.goto(f"{url}?session={sid}&ws=w")
        page.get_by_role("button", name="Cần duyệt").click()
        page.get_by_label("Lọc theo lý do cần duyệt").select_option("uses_free")
        page.locator(".case-row").first.click()
        page.get_by_role("button", name="Từ chối và chạy lại").click()
        assert "cần ghi lý do" in page.locator("[data-err]").inner_text()
        page.get_by_label("Ảnh chụp chứng minh điều gì", exact=False).fill("Status shows Closed")
        with page.expect_response(lambda response: response.url.endswith("/api/review-pass")) as saved:
            page.get_by_role("button", name="Duyệt PASS").click()
        assert saved.value.ok
        review = store.case(sid, "C1")["result"]["review"]
        assert review["status"] == "APPROVE" and "Closed" in review["reason"] and not dialogs
    finally:
        srv.shutdown()


def test_accordions_and_dom_stay_stable_across_live_updates(tmp_path, page):
    sid = _session(tmp_path)
    store.add_cases(sid, [{"id": "C2", "title": "Second case"}])
    store.update_case(sid, "C1", analysis={"verdict": "ready", "steps": [{"n": 1, "action": "Open"}]},
                      result={"verdict": "PASS", "steps": [{"n": 1, "status": "PASS", "checks": [{"detail": "ok"}]}]})
    store.set_phase(sid, "RUN")
    srv, url = _serve()
    try:
        page.goto(f"{url}?session={sid}&ws=w")
        page.locator(".case-row").first.click()
        acc = page.locator("#case-detail details.compare").first
        acc.locator("summary").click()
        assert acc.evaluate("el => el.open") is True

        # Mark DOM node to verify no-op refresh does not replace it (zero flicker)
        page.evaluate("document.querySelector('#case-detail details.compare').__marker = 42")
        page.evaluate("() => load()")
        assert page.evaluate("document.querySelector('#case-detail details.compare')?.__marker") == 42
        assert acc.evaluate("el => el.open") is True

        # Trigger a real update on the same case: accordion MUST remain open
        store.update_case(sid, "C1", result={"verdict": "PASS", "seconds": 3.5,
                                             "steps": [{"n": 1, "status": "PASS", "checks": [{"detail": "ok"}, {"detail": "ok2"}]}]})
        expect(page.locator("#case-detail")).to_contain_text("2 phép kiểm")
        assert page.locator("#case-detail details.compare").first.evaluate("el => el.open") is True
    finally:
        srv.shutdown()


@pytest.mark.parametrize("width,height", [(1440, 600), (900, 650), (390, 680)])
def test_review_dashboard_scrolls_as_one_page(tmp_path, page, width, height):
    sid = _session(tmp_path)
    store.add_cases(sid, [{"id": f"C{i}", "title": f"Case {i}"} for i in range(2, 41)])
    for i in range(1, 20):
        store.update_case(sid, f"C{i}", analysis={"verdict": "needs_info", "questions": ["Which value?"]}, status="REVIEW")
    store.set_phase(sid, "REVIEW")
    srv, url = _serve()
    try:
        page.set_viewport_size({"width": width, "height": height})
        page.goto(f"{url}?session={sid}&ws=w")
        page.locator("#notice li").last.wait_for(state="attached")
        heading = page.locator(".sess-head")
        heading.hover()
        page.mouse.wheel(0, 575)
        page.wait_for_function("window.scrollY >= 500")
        assert heading.bounding_box()["y"] < 0
        assert page.locator("#view-sessions").evaluate("el => el.scrollTop") == 0
        page.locator(".case-row").last.scroll_into_view_if_needed()
        assert page.locator("#cases").evaluate("el => el.scrollTop") == 0

        if width <= 700:
            case_row = page.locator('[data-case-id="C40"]')
            case_row.click()
            page.wait_for_function("window.scrollY === 0")
            assert page.locator("#case-detail .detail-title:visible").inner_text() == "Case 40"
            page.locator("#case-back").click()
            page.wait_for_function("window.scrollY > 500")
            assert case_row.evaluate("el => el === document.activeElement")
    finally:
        srv.shutdown()
