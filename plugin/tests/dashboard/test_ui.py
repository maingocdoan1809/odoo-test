"""The built page in a real browser, against the real handler, with the sample workbook and the fake Odoo."""
import threading
from http.server import ThreadingHTTPServer

import pytest

from oqa import home, session
from oqa.dashboard import app, inbox
from make_workbook import sample
from recipes import GOOD
from tests.test_recipe import write_recipe

playwright = pytest.importorskip("playwright.sync_api")


@pytest.fixture
def page(monkeypatch, ready_home):
    if not app.PAGE.is_file():
        pytest.skip("the dashboard page is not built (npm run build in plugin/dashboard-ui)")
    server = ThreadingHTTPServer(("127.0.0.1", 0), app.Handler)
    port = server.server_port
    monkeypatch.setattr(app, "HOSTS", {f"127.0.0.1:{port}"})
    threading.Thread(target=server.serve_forever, daemon=True).start()
    with playwright.sync_playwright() as p:
        browser = p.chromium.launch()
        tab = browser.new_page(viewport={"width": 1500, "height": 900})
        tab.set_default_timeout(8000)
        tab.base = f"http://127.0.0.1:{port}/#"
        yield tab
        browser.close()
    server.shutdown()
    server.server_close()


def test_a_workspace_is_created_from_the_form_and_a_wrong_password_says_so(page, odoo):
    page.goto(page.base + "/new")
    for name, value in (("name", "rtd"), ("url", odoo.url), ("db", "demo"), ("login", "admin"), ("password", "wrong")):
        page.fill(f"input[name={name}]", value)
    page.get_by_role("button", name="Tạo và kiểm tra").click()
    page.get_by_text("refused").wait_for()
    assert home.root().joinpath("workspaces", "rtd").exists() is False
    page.fill("input[name=password]", "secret")
    page.get_by_role("button", name="Tạo và kiểm tra").click()
    page.get_by_role("heading", name="rtd").wait_for()
    assert (home.root() / "workspaces" / "rtd" / "workspace.json").is_file() and "secret" not in page.content()


def test_uploading_a_workbook_asks_the_agent_and_the_page_shows_when_an_agent_answers(page, odoo, tmp_path):
    from oqa import workspace
    workspace.create("rtd", odoo.url, "demo", "admin", "secret")
    page.goto(page.base + "/w/rtd")
    page.get_by_text("Chưa có agent").first.wait_for()
    page.set_input_files("input[type=file]", str(sample(tmp_path / "ban-hang.xlsx")))
    page.get_by_text("gọi /odoo-test:dashboard để agent nhận việc").wait_for()
    request = inbox.all_requests()[0]
    assert (request["type"], request["params"]["workspace"], request["params"]["name"]) == ("analyze", "rtd", "ban-hang.xlsx")
    assert request["params"]["file"].endswith("ban-hang.xlsx") and (home.root() / "uploads").is_dir()
    inbox.take_next()                                                                                  # an agent takes the request
    page.get_by_text("Agent sẵn sàng").first.wait_for()
    page.get_by_text("Agent đang làm việc").wait_for()


def test_an_analysis_a_session_and_a_finished_run_are_readable_on_their_pages(page, started, session_id, tmp_path):
    analysis_id, analysis = started
    page.goto(page.base + f"/w/rtd/a/{analysis_id}")
    page.get_by_text("Xác nhận báo giá").first.wait_for()
    assert page.get_by_text("1 sheet · 1 case").count() == 1
    page.get_by_role("button", name="Mở phiên " + session_id).wait_for()                                 # the analysis already has its session
    folder = session.find(session_id)
    home.write_json(folder / "results" / "TC-SO-01.json", {"id": "TC-SO-01", "status": "FAIL", "reason": "Expected Done, the screen shows Draft", "paused": None,
                    "steps": [{"n": 1, "action": "Mở", "expected": "Danh sách báo giá hiển thị", "actual": "visible", "status": "PASS", "shots": [], "commands": []},
                              {"n": 3, "action": "Nhấn Xác nhận", "expected": "Trạng thái là Đã xác nhận", "actual": "Draft", "status": "FAIL", "shots": [], "commands": []}]})
    home.write_json(folder / "run-state" / "TC-SO-01.json", {"status": "FAIL", "cursor": 3, "steps": {}, "paused": None})
    page.goto(page.base + f"/w/rtd/s/{session_id}/run")
    page.get_by_text("Phiên đã hoàn tất").wait_for()
    page.get_by_text("Expected Done, the screen shows Draft").wait_for()
    page.get_by_text("Draft", exact=True).first.wait_for()
    page.goto(page.base + f"/w/rtd/s/{session_id}/report")
    page.get_by_text("Tỷ lệ đạt 0%").wait_for()
    assert page.get_by_role("link").filter(has_text="Tải report.xlsx").get_attribute("href").endswith("report.xlsx")


def test_while_the_agent_analyses_the_input_is_hidden_and_its_steps_and_thoughts_show_live(page, odoo, tmp_path):
    from oqa import workspace
    workspace.create("rtd", odoo.url, "demo", "admin", "secret")
    page.goto(page.base + "/w/rtd")
    page.get_by_text("Kéo file Excel vào đây").wait_for()
    page.set_input_files("input[type=file]", str(sample(tmp_path / "ban-hang.xlsx")))
    page.get_by_role("heading", name="Đang phân tích testcase").wait_for()
    assert page.get_by_text("Kéo file Excel vào đây").count() == 0                                   # the input is gone while work runs
    assert page.get_by_role("progressbar").count() >= 1
    request = inbox.take_next()
    inbox.note(request["id"], "Đọc sheet TC (1 case)")
    inbox.note(request["id"], "E5:E7 gộp ô, ba dòng đánh số nên là ba bước", kind="thought")
    page.get_by_text("Đọc sheet TC (1 case)").wait_for()
    page.get_by_text("E5:E7 gộp ô, ba dòng đánh số nên là ba bước").wait_for()
    page.get_by_text("Suy nghĩ của agent").wait_for()
    inbox.note(request["id"], "Gửi analysis")
    inbox.finish(request["id"], True, "Đã lưu 1 case")                                              # no analysis id: the page has nowhere to go
    page.get_by_role("heading", name="Đã phân tích xong").wait_for()
    assert page.get_by_text("Kéo file Excel vào đây").count() == 0
    page.get_by_role("button", name="Phân tích file khác").click()
    page.get_by_text("Kéo file Excel vào đây").wait_for()                                           # a finished request no longer blocks the next upload


def test_a_failed_analysis_shows_the_reason_and_lets_the_user_try_again(page, odoo, tmp_path):
    from oqa import workspace
    workspace.create("rtd", odoo.url, "demo", "admin", "secret")
    page.goto(page.base + "/w/rtd")
    page.set_input_files("input[type=file]", str(sample(tmp_path / "ban-hang.xlsx")))
    page.get_by_role("heading", name="Đang phân tích testcase").wait_for()                            # the request exists now
    inbox.finish(inbox.take_next()["id"], False, "File không có sheet nào đọc được")
    page.get_by_role("heading", name="Không phân tích được").wait_for()
    page.get_by_text("Thất bại").first.wait_for()
    page.get_by_text("File không có sheet nào đọc được").wait_for()
    page.get_by_role("button", name="Phân tích file khác").click()
    page.get_by_text("Kéo file Excel vào đây").wait_for()


def current(page):
    return page.evaluate("location.hash")


def test_a_finished_analysis_moves_the_page_to_the_analyze_step(page, started, session_id, ready_home, tmp_path):
    analysis_id, _ = started                                                                          # session_id stored this analysis
    page.goto(page.base + "/w/rtd")
    page.set_input_files("input[type=file]", str(sample(tmp_path / "ban-hang.xlsx")))
    page.get_by_role("heading", name="Đang phân tích testcase").wait_for()
    inbox.finish(inbox.take_next()["id"], True, "Đã lưu", {"analysis": analysis_id})
    page.wait_for_function("hash => location.hash === hash", arg=f"#/w/rtd/a/{analysis_id}")
    page.get_by_text("Xác nhận báo giá").first.wait_for()


def test_confirming_testcases_prepares_them_then_the_page_goes_to_run_and_a_finished_run_goes_to_the_report(page, session_id, started, tmp_path):
    from oqa.cli import main
    analysis_id, _ = started
    page.goto(page.base + f"/w/rtd/a/{analysis_id}")
    page.get_by_role("button", name="Mở phiên " + session_id).wait_for()                               # this analysis already has a session
    page.goto(page.base + f"/w/rtd/s/{session_id}/review")
    page.get_by_role("heading", name="Xác nhận testcase").wait_for()
    page.get_by_role("button", name="Xác nhận và chuẩn bị (1 case)").click()
    page.get_by_role("heading", name="Đang soạn recipe").wait_for()                                     # the agent prepares what the case needs
    request = inbox.all_requests()[0]
    assert (request["type"], request["params"]["session"], request["params"]["confirmed"], request["params"]["cases"]) == ("start", session_id, "true", ["TC-SO-01"])
    write_recipe(session_id, GOOD)
    inbox.take_next()
    assert main(["recipe", "approve", session_id, "--case", "TC-SO-01", "--offline"]) == 0             # what the agent does after its check is green
    inbox.finish(request["id"], True, "Đã chuẩn bị 1 case", {"session": session_id})
    page.wait_for_function("hash => location.hash === hash", arg=f"#/w/rtd/s/{session_id}/run")
    folder = session.find(session_id)
    home.write_json(folder / "run-state" / "TC-SO-01.json", {"status": "PAUSED", "cursor": 2, "steps": {}, "paused": {"case": "TC-SO-01", "command": "c3"}})
    page.get_by_text("Tạm dừng ở TC-SO-01 · c3").wait_for()
    home.write_json(folder / "run-state" / "TC-SO-01.json", {"status": "PASS", "cursor": 4, "steps": {}, "paused": None})
    home.write_json(folder / "results" / "TC-SO-01.json", {"id": "TC-SO-01", "status": "PASS", "reason": "", "steps": [], "paused": None})
    page.wait_for_function("hash => location.hash === hash", arg=f"#/w/rtd/s/{session_id}/report")


def test_opening_the_page_on_old_results_does_not_jump_anywhere(page, started, ready_home):
    analysis_id, _ = started
    done = inbox.create("analyze", {"workspace": "rtd", "file": "/x.xlsx"})
    inbox.take_next()
    inbox.finish(done["id"], True, "old", {"analysis": analysis_id})
    page.goto(page.base + "/w/rtd")
    page.wait_for_timeout(3500)
    assert current(page) == "#/w/rtd"


@pytest.fixture
def open_question(started, session_id, tmp_path):
    """The sample analysis with its only case waiting for an answer."""
    import json
    from oqa.cli import main
    analysis_id, analysis = started
    analysis["cases"][0].update(verdict="needs_info", questions=[{"ref": "TC!B5", "quote": "TC-SO-01", "text": "Dữ liệu mẫu là gì?"}])
    draft = tmp_path / "again.json"
    draft.write_text(json.dumps(analysis, ensure_ascii=False), encoding="utf-8")
    assert main(["analyze", "submit", str(draft), "--ws", "rtd"]) == 0
    return analysis_id


def test_skipping_a_case_only_saves_state_and_one_button_sends_skips_and_answers_together(page, open_question):
    from oqa.testcase import store
    page.goto(page.base + f"/w/rtd/a/{open_question}")
    box = page.get_by_label("Trả lời TC-SO-01: Dữ liệu mẫu là gì?")
    box.wait_for()
    send = page.get_by_role("button", name="Gửi yêu cầu cho AI")
    assert send.is_disabled()                                                                            # nothing decided yet
    box.fill("Khách hàng Azure Interior")
    send.wait_for()
    page.get_by_role("button", name="Gửi yêu cầu cho AI (0 bỏ qua · 1 trả lời)").wait_for()
    page.get_by_text("TC-SO-01").first.click()                                                           # open the case row
    page.get_by_role("button", name="Bỏ qua TC-SO-01").click()
    page.get_by_text("Sẽ bỏ qua").wait_for()
    assert store.skipped("rtd", open_question) == [] and inbox.all_requests() == []                      # a click saves no request, only the page state
    assert page.get_by_label("Trả lời TC-SO-01: Dữ liệu mẫu là gì?").count() == 0                         # a skipped case needs no answer
    page.get_by_role("button", name="Không bỏ qua TC-SO-01").click()
    box = page.get_by_label("Trả lời TC-SO-01: Dữ liệu mẫu là gì?")
    box.wait_for()
    assert box.input_value() == "Khách hàng Azure Interior"                                              # the draft survived
    page.get_by_role("button", name="Gửi yêu cầu cho AI (0 bỏ qua · 1 trả lời)").click()
    page.get_by_role("heading", name="Đang phân tích lại theo câu trả lời").wait_for()
    request = inbox.all_requests()[0]
    assert (request["type"], request["params"]["answers"], request["params"]["skipped"]) == ("answer", 1, 0)
    assert store.answers("rtd", open_question)[0]["answer"] == "Khách hàng Azure Interior"


def test_skipped_cases_go_to_the_agent_with_the_send_button(page, open_question):
    from oqa.testcase import store
    page.goto(page.base + f"/w/rtd/a/{open_question}")
    page.get_by_text("TC-SO-01").first.click()
    page.get_by_role("button", name="Bỏ qua TC-SO-01").click()
    page.get_by_role("button", name="Gửi yêu cầu cho AI (1 bỏ qua · 0 trả lời)").click()
    page.get_by_role("heading", name="Đang phân tích lại theo câu trả lời").wait_for()
    assert store.skipped("rtd", open_question) == ["TC-SO-01"] and inbox.all_requests()[0]["params"]["skipped"] == 1


def test_a_partial_run_says_what_is_not_tested_and_offers_to_write_the_missing_recipes(page, two_cases):
    folder = session.find(two_cases)
    home.write_json(folder / "run-state" / "TC-SO-01.json", {"status": "PASS", "cursor": 4, "steps": {}, "paused": None})
    home.write_json(folder / "results" / "TC-SO-01.json", {"id": "TC-SO-01", "status": "PASS", "reason": "", "steps": [], "paused": None})
    page.goto(page.base + f"/w/rtd/s/{two_cases}/run")
    page.get_by_text("Đã chạy 1/2 case, còn 1 chưa test").wait_for()                                   # not "Phiên đã hoàn tất"
    assert page.get_by_text("Phiên đã hoàn tất").count() == 0
    page.get_by_text("1 case chưa có script.").wait_for()
    page.get_by_role("button", name="Chuẩn bị script cho các case còn lại").click()
    page.get_by_text("1 case chưa có script.").wait_for(state="hidden")                                 # the run screen does not show the agent card
    assert page.get_by_role("heading", name="Đang soạn recipe").count() == 0
    request = inbox.all_requests()[0]
    assert (request["type"], request["params"]["session"]) == ("start", two_cases)                      # the same session, not a new one
    page.goto(page.base + f"/w/rtd/s/{two_cases}/report")
    page.get_by_text("Còn 1 case chưa test").wait_for()
    page.get_by_text("Tỷ lệ đạt 50%").wait_for()                                                         # over all ready cases, not only the ones that ran
