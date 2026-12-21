from types import SimpleNamespace

from oqa.browser import chromium


class Page:
    def __init__(self, size):
        self.size, self.set = size, None

    def wait_for_timeout(self, ms):
        pass

    def evaluate(self, js):
        return self.size

    def set_viewport_size(self, size):
        self.set = size


def test_viewport_is_pinned_to_what_the_window_shows_whatever_the_screen_ratio():
    for size in ([1488, 778], [1366, 640], [2560, 1300]):
        page = Page(size)
        chromium.fit_window(page)
        assert page.set == {"width": size[0], "height": size[1]}


def test_a_tiny_or_failing_window_never_breaks_the_run():
    page = Page([300, 200])
    chromium.fit_window(page)
    assert page.set == {"width": 800, "height": 500}
    broken = SimpleNamespace(wait_for_timeout=lambda ms: None, evaluate=lambda js: (_ for _ in ()).throw(RuntimeError("x")))
    chromium.fit_window(broken)                         # no exception


def test_headed_browsers_start_maximised_and_headless_ones_do_not(monkeypatch):
    seen = []

    class Chromium:
        def launch(self, **options):
            seen.append(options)
            return "browser"

    pw = SimpleNamespace(chromium=Chromium())
    chromium.launch(pw, headless=False)
    chromium.launch(pw, headless=True)
    assert seen[0]["args"] == ["--start-maximized"] and "--start-maximized" not in seen[1].get("args", [])


def test_maximize_asks_the_window_not_the_viewport():
    sent = []

    class Session:
        def send(self, method, params=None):
            sent.append((method, params))
            return {"windowId": 7}

    page = SimpleNamespace(context=SimpleNamespace(new_cdp_session=lambda page: Session()), wait_for_timeout=lambda ms: None)
    chromium.maximize(page)
    assert sent == [("Browser.getWindowForTarget", None), ("Browser.setWindowBounds", {"windowId": 7, "bounds": {"windowState": "maximized"}})]
    chromium.maximize(SimpleNamespace(context=SimpleNamespace(new_cdp_session=lambda page: (_ for _ in ()).throw(RuntimeError("x")))))   # never breaks a run
