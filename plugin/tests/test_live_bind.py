from unittest.mock import MagicMock

from oqa.run import case


def test_live_binds_each_case_to_its_own_log_and_folder(tmp_path, monkeypatch):
    """One browser, two cases: each gets a fresh step log, its own evidence folder and data keys."""
    page = MagicMock()
    page.viewport_size = {"width": 1920, "height": 1080}
    pw = MagicMock()
    browser = pw.chromium.launch.return_value
    context = browser.new_context.return_value
    context.new_page.return_value = page
    monkeypatch.setattr("playwright.sync_api.sync_playwright", lambda: MagicMock(start=lambda: pw))
    monkeypatch.setattr(case, "launch", lambda p, headless=True, **kw: browser)
    monkeypatch.setattr(case.workspace, "load", lambda ws: {"name": ws, "envs": {"main": {"url": "http://x", "db": "d"}}, "test_prefix": "T_"})
    monkeypatch.setattr(case.workspace, "env", lambda ws, env: {"url": "http://x", "db": "d"})
    monkeypatch.setattr(case.workspace, "credentials", lambda ws, env, profile: ("u", "p"))
    monkeypatch.setattr(case, "Rpc", lambda *a, **k: MagicMock())
    live = case.Live("w", "main", "admin", tmp_path / "a", case="C1", plan={"steps": [1]})
    first = live.o
    first.log["steps"].append({"n": 1})
    live.bind_case("C2", {"steps": [1, 2]}, tmp_path / "b")
    assert live.o is not first and live.o.log["steps"] == [] and live.o.case == "C2"
    assert live.out == tmp_path / "b" and (tmp_path / "b" / "evidence").is_dir()
    assert live.data.case == "C2" and live.ns["o"] is live.o


def test_failed_first_goto_stops_playwright(tmp_path, monkeypatch):
    """A goto timeout while opening the browser must stop Playwright, or the next start in the thread fails with 'Sync API inside the asyncio loop'."""
    page = MagicMock()
    page.goto.side_effect = TimeoutError("Page.goto: Timeout 45000ms exceeded")
    pw = MagicMock()
    browser = pw.chromium.launch.return_value
    browser.new_context.return_value.new_page.return_value = page
    monkeypatch.setattr("playwright.sync_api.sync_playwright", lambda: MagicMock(start=lambda: pw))
    monkeypatch.setattr(case, "launch", lambda p, headless=True, **kw: browser)
    monkeypatch.setattr(case.workspace, "load", lambda ws: {"name": ws, "envs": {"main": {"url": "http://x", "db": "d"}}, "test_prefix": "T_"})
    monkeypatch.setattr(case.workspace, "env", lambda ws, env: {"url": "http://x", "db": "d"})
    monkeypatch.setattr(case.workspace, "credentials", lambda ws, env, profile: ("u", "p"))
    monkeypatch.setattr(case, "Rpc", lambda *a, **k: MagicMock())
    try:
        case.Live("w", "main", "admin", tmp_path / "a", case="C1", plan={"steps": [1]})
    except TimeoutError:
        pass
    else:
        raise AssertionError("the timeout must reach the caller")
    pw.stop.assert_called()
    browser.close.assert_called()
