"""Multi-language checks in one case: isolated o.as_profile(...) and quick o.control.set_lang / as_lang."""
import re
from types import SimpleNamespace

import pytest

from oqa.run import prompts
from oqa.ui import locale
from oqa.ui.controls import Controls
from oqa.ui.debug_data import LABELS
from oqa.ui.errors import ToolError


class FakeRpc:
    def __init__(self, lang="en_US", langs=(("en_US", "English (US)"), ("ja_JP", "Japanese"))):
        self.uid = 7
        self.user_context = {"lang": lang}
        self._langs = [{"code": c, "name": n} for c, n in langs]
        self.calls = []

    def search_read(self, model, domain=None, fields=None, limit=80, order=None):
        assert model == "res.lang"
        return list(self._langs)

    def call(self, model, method, args=None, kwargs=None, write=False):
        self.calls.append((model, method, args, write))
        return True


class FakePage:
    def __init__(self, url="http://odoo.test/web", browser=None):
        self.url = url
        self.viewport_size = {"width": 1920, "height": 1080}
        self.context = SimpleNamespace(browser=browser, request="req")
        self.reloads = 0
        self.closed = False
        self.gotos = []
        self.init_scripts = []

    def reload(self, wait_until="domcontentloaded", timeout=30000):
        self.reloads += 1

    def set_default_timeout(self, ms):
        pass

    def add_init_script(self, script):
        self.init_scripts.append(script)

    def goto(self, url, wait_until="domcontentloaded", timeout=45000):
        self.gotos.append(url)
        self.url = url

    def close(self):
        self.closed = True


def _make_o(lang="en_US", browser=None):
    rpc = FakeRpc(lang=lang)
    page = FakePage(browser=browser)
    o = SimpleNamespace(
        page=page, rpc=rpc, profile="admin_en", ws="w1", env_name="main",
        model="sale.order", action_xmlid="sale.action_orders", screens={"a": {}},
        data=SimpleNamespace(_lang={"date_format": "%m/%d/%Y"}),
        _wait_view=lambda: None, settle=lambda: None,
    )
    o.control = Controls(o)
    return o


def test_set_lang_switches_reloads_clears_cache_and_restores():
    o = _make_o("en_US")
    assert o.control.lang() == "en_US"
    assert [x["code"] for x in o.control.langs()] == ["en_US", "ja_JP"]

    prev = o.control.set_lang("ja_JP")
    assert prev == "en_US" and o.control.lang() == "ja_JP"
    assert o.data._lang is None and o.page.reloads == 1
    assert o.rpc.calls == [("res.users", "write", [[7], {"lang": "ja_JP"}], True)]

    # no-op when already in ja_JP
    assert o.control.set_lang("ja_JP") == "ja_JP"
    assert o.page.reloads == 1 and len(o.rpc.calls) == 1

    # restore puts back original en_US once
    assert o.control.restore_lang() == "en_US"
    assert o.control.lang() == "en_US"
    assert o.rpc.calls[-1] == ("res.users", "write", [[7], {"lang": "en_US"}], True)
    assert o.control.restore_lang() is None


def test_set_lang_rejects_uninstalled_language():
    o = _make_o("en_US")
    with pytest.raises(ToolError, match="not active"):
        o.control.set_lang("fr_FR")
    assert o.rpc.calls == [] and o.page.reloads == 0


def test_as_lang_restores_even_on_error():
    o = _make_o("en_US")
    with pytest.raises(RuntimeError, match="boom"):
        with o.control.as_lang("ja_JP"):
            assert o.control.lang() == "ja_JP"
            raise RuntimeError("boom")
    assert o.control.lang() == "en_US" and o.page.reloads == 2


def test_as_profile_uses_isolated_context_and_restores_on_exit(monkeypatch):
    created = {}

    class FakeContext:
        def __init__(self):
            self.request = "ja-req"
            self.closed = False
            self.page = FakePage()
            created["ctx"] = self

        def new_page(self):
            return self.page

        def close(self):
            self.closed = True

    class FakeBrowser:
        def new_context(self, **kw):
            return FakeContext()

    class FakeProfileRpc(FakeRpc):
        def __init__(self, url, db, browser_request=None):
            super().__init__(lang="ja_JP")
            created["rpc_init"] = (url, db, browser_request)

        def login(self, login, password):
            created["login"] = (login, password)
            return self

    monkeypatch.setattr(locale, "Rpc", FakeProfileRpc)
    monkeypatch.setattr(locale.workspace, "load", lambda name: {"name": name})
    monkeypatch.setattr(locale.workspace, "env", lambda ws, env: {"url": "http://odoo.test", "db": "db1"})
    monkeypatch.setattr(locale.workspace, "credentials", lambda ws, env, prof: (prof, "pw"))

    o = _make_o("en_US", browser=FakeBrowser())
    home_page, home_rpc = o.page, o.rpc
    failure_pages = []
    o.shot = lambda caption, targets=(), ok=True: failure_pages.append((o.page, ok, caption))
    with pytest.raises(ValueError, match="check fail"):
        with locale.as_profile(o, "admin_ja"):
            assert o.profile == "admin_ja" and o.control.lang() == "ja_JP"
            assert o.page is created["ctx"].page and o.data._lang is None
            assert created["login"] == ("admin_ja", "pw")
            raise ValueError("check fail")
    assert o.page is home_page and o.rpc is home_rpc and o.profile == "admin_en"
    assert o.model == "sale.order" and created["ctx"].page.closed and created["ctx"].closed
    # The failure picture shows the profile's page, not the page restored afterwards.
    assert failure_pages and failure_pages[0][0] is created["ctx"].page and failure_pages[0][1] is False


def test_debug_data_labels_match_japanese_and_vietnamese():
    for text in ("Data", "Raw Data", "View Data", "データ", "データを表示", "Dữ liệu", "Xem dữ liệu"):
        assert re.fullmatch(LABELS["data"], text, re.I)
    for text in ("Metadata", "View Metadata", "メタデータ", "メタデータを表示", "Siêu dữ liệu", "Xem siêu dữ liệu"):
        assert re.fullmatch(LABELS["metadata"], text, re.I)


def test_api_documents_as_profile_and_as_lang():
    api = prompts.api()
    assert "o.as_profile(" in api and "o.control.as_lang(" in api and "o.control.set_lang(" in api


def test_lint_allows_codes_cited_in_testcase_but_blocks_run_numbers():
    from oqa.run import lint
    script = 'def test(o, data):\n    with o.step(1, "Run cron"):\n        o.list.open_row("CR0016")\n        o.expect_text("CR0016")\n'
    assert lint.check(script, case_text="6. Chờ CR0016 thực hiện xử lý") == []
    assert any("CR0016" in p for p in lint.check(script))
    invented = script.replace("CR0016", "INC00055803")
    assert any("INC00055803" in p for p in lint.check(invented, case_text="6. Chờ CR0016 thực hiện xử lý"))


def test_list_search_matches_english_japanese_and_vietnamese_suggestions():
    from oqa.ui.listview import ListView

    for label, suggestion in (("Key", "Search Key for: cr"), ("キー", "検索 キー for: cr"), ("Khóa", "Tìm kiếm Khóa cho: cr")):
        clicked = []

        class Item:
            def __init__(self, text):
                self._text = text

            def inner_text(self):
                return self._text

            def click(self):
                clicked.append(self._text)

        class Box:
            def fill(self, value):
                pass

        root = SimpleNamespace(locator=lambda sel: SimpleNamespace(first=Box()))
        o = SimpleNamespace(page=object(), visible=lambda sel, scope: [Item(suggestion)], shot=lambda *a: None, settle=lambda: None)
        ListView(o)._search(root, label, "cr")
        assert clicked == [suggestion]
