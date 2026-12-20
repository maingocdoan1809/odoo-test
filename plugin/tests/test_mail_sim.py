"""Fake incoming email (data.mail_in) and the outgoing-queue check; the search menu text names custom filter and custom group."""
from email import message_from_string
from types import SimpleNamespace

import pytest

from oqa.run import lint, prompts
from oqa.ui import mailsim
from oqa.ui.data import Data
from oqa.ui.errors import ToolError

SCRIPT = '''
def test(o, data):
    with o.setup():
        data.mail_in(subject=data.key("mail"), body="Hello", sender="a@x.test", to="support@x.test", key="t")
    with o.step(1, "Open"):
        o.open("m.action")
        o.expect_visible(view="records")
'''


class Rpc:
    def __init__(self, servers=()):
        self.servers, self.calls = list(servers), []

    def search_read(self, model, domain=None, fields=None, limit=80, order=None):
        if model == "ir.mail_server":
            return self.servers
        return [{"message_id": "<old@odoo>"}]

    def call(self, model, method, args=None, kwargs=None, write=False):
        self.calls.append((model, method, args))
        return 42


def _data(rpc, allowed=(("mail.thread", "message_process"),)):
    o = SimpleNamespace(rpc=rpc, in_setup=True, current=None, under_test=set(), setup_allowed=set(allowed), log={"rpc_writes": []})
    return Data(o, case="C1", run_id="r1")


def test_mail_in_is_an_approved_setup_call_only():
    assert lint.check(SCRIPT, setup_allowed={("mail.thread", "message_process")}) == []
    problems = lint.check(SCRIPT, setup_allowed=set())
    assert any("message_process on mail.thread was not approved" in p for p in problems)
    outside = SCRIPT.replace("    with o.setup():\n        data.mail_in", "    with o.step(0, 'x'):\n        data.mail_in")
    assert any("outside `with o.setup():`" in p for p in lint.check(outside))


def test_incoming_mail_goes_through_message_process_and_replies_thread():
    rpc = Rpc()
    data = _data(rpc)
    data.refs["t"] = 5
    rid = data.mail_in(subject="Re: help", body="more", sender="a@x.test", to="support@x.test", model="helpdesk.ticket", reply_to="t", key="r")
    model, method, args = rpc.calls[0]
    assert (model, method) == ("mail.thread", "message_process") and args[0] == "helpdesk.ticket" and rid == 42 and data.refs["r"] == 42
    sent = message_from_string(args[1])
    assert sent["In-Reply-To"] == "<old@odoo>" and sent["To"] == "support@x.test" and sent["Message-Id"].endswith("@oqa.test>")


def test_an_unapproved_mail_is_noted_and_an_active_mail_server_warns():
    unapproved = _data(Rpc(), allowed=())
    assert unapproved.mail_in(subject="s", body="b", sender="a@x.test", to="b@x.test") == 42
    assert "not_approved" in unapproved.o.log["write_notes"][0]["notes"]
    data = _data(Rpc([{"name": "Gmail", "smtp_host": "smtp.gmail.com"}]))
    assert data.mail_in(subject="s", body="b", sender="a@x.test", to="b@x.test") == 42
    assert "Gmail" in data.o.log["warnings"][0]


def test_api_names_ready_custom_filter_and_custom_group_and_email():
    text = prompts.api()
    assert "READY item" in text and "CUSTOM filter" in text and "CUSTOM group" in text
    assert "o.list.group_by" in text and "data.mail_in" in text and "Search menu (" in text


def test_developer_mode_menu_labels_and_api_text():
    import re
    from oqa.ui.debug_data import LABELS
    for text in ("Data", "Raw Data", "View Data"):
        assert re.fullmatch(LABELS["data"], text, re.I)
    assert not re.fullmatch(LABELS["data"], "Metadata", re.I) and re.fullmatch(LABELS["metadata"], "View Metadata", re.I)
    api = prompts.api()
    assert "o.expect_record_data" in api and "o.control.debug(False)" in api and "stored value" in open(prompts.PROMPTS / "analyze.md", encoding="utf-8").read()


def test_field_tooltip_is_read_from_the_label_not_by_hovering():
    api = prompts.api()
    assert "o.expect_field_help" in api and "Read the label, never hover" in api and 'mode="normal"' in api
