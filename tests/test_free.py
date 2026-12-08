"""o.free: the escape hatch for actions no dedicated method covers."""
from types import SimpleNamespace

import pytest

from oqa.run import lint
from oqa.ui.errors import ToolError
from oqa.ui.free import Free


class Rpc:
    url = "http://odoo.test"

    def __init__(self):
        self.calls = []

    def call(self, model, method, args=None, kwargs=None, write=False):
        self.calls.append((model, method, args, kwargs, write))
        return 42


class Page:
    url = "http://odoo.test/"

    def goto(self, url, wait_until="load", timeout=30000):
        self.url = url


def make():
    o = SimpleNamespace(rpc=Rpc(), page=Page(), log={"steps": [], "rpc_writes": []}, current={"n": 2}, model="x", settle=lambda: None)
    return o, Free(o)


def test_rpc_runs_any_method_and_is_logged():
    o, free = make()
    assert free("rpc", "no data method writes mail.message body", model="mail.message", method="create", args=[[{"body": "x"}]]) == 42
    assert o.rpc.calls[0][-1] is True
    assert o.log["rpc_writes"] == [{"op": "create", "model": "mail.message", "free": True}]
    assert o.log["free"][0]["step"] == 2 and o.log["free"][0]["action"] == "rpc"


def test_goto_resolves_path_and_refuses_database_manager():
    o, free = make()
    free.do_goto("/inquiry")
    assert o.page.url == "http://odoo.test/inquiry"
    with pytest.raises(ToolError, match="databases"):
        free.do_goto("/web/database/manager")
    with pytest.raises(ToolError, match="databases"):
        free.do_goto("/WEB/DATABASE/drop")


def test_why_action_and_params_are_checked():
    o, free = make()
    with pytest.raises(ToolError, match="why"):
        free("http", "", path="/x")
    with pytest.raises(ToolError, match="no action"):
        free("nothing", "long enough reason")
    with pytest.raises(ToolError, match="wrong parameters"):
        free("http", "long enough reason", nope=1)


SCRIPT = """def test(o, data):
    with o.step(1, "Visit"):
        o.free('goto', why='public form has no dedicated method', path='/inquiry', public=True)
        o.expect_visible('Submit')
"""


def test_lint_accepts_free_with_why_and_rejects_without():
    assert lint.check(SCRIPT) == []
    assert any("why" in p for p in lint.check(SCRIPT.replace(", why='public form has no dedicated method'", "")))
    assert any("literal string" in p for p in lint.check(SCRIPT.replace("'goto'", "act")))


def test_open_accepts_url_and_public_flag():
    from oqa.ui.session import Odoo
    o, free = make()
    o.free, o.log = free, {"steps": [], "rpc_writes": []}
    o.current = None
    Odoo.open(o, "/inquiry")
    assert o.page.url == "http://odoo.test/inquiry" and "free" not in o.log
    with pytest.raises(ToolError, match="XML ID"):
        Odoo.open(o, "base.action_x", public=True)
    with pytest.raises(ToolError, match="no record"):
        Odoo.open(o, "/inquiry", 5)


def test_http_sends_form_and_json_with_distinct_playwright_kwargs():
    calls = []

    class Resp:
        status = 200

        def text(self):
            return "ok"

    class Req:
        def fetch(self, url, **kw):
            calls.append((url, kw))
            return Resp()

    o, free = make()
    o.page.context = SimpleNamespace(request=Req())
    assert free("http", "submit form to public controller", path="/submit", method="POST", form={"a": "1"})["status"] == 200
    assert calls[-1] == ("http://odoo.test/submit", {"method": "POST", "headers": {}, "form": {"a": "1"}})
    assert free("http", "post json payload to endpoint", path="/api", method="POST", json_body={"a": 1})["status"] == 200
    assert calls[-1] == ("http://odoo.test/api", {"method": "POST", "headers": {}, "data": {"a": 1}})
    with pytest.raises(ToolError, match="not both"):
        free("http", "cannot pass both bodies", path="/api", json_body={"a": 1}, form={"a": "1"})
