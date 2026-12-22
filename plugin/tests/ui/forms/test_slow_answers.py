"""Odoo that is slow to answer still shows the old value: a check waits for it instead of calling it a finding."""
import pytest

from oqa.browser import dispatch
from tests.ui.forms.test_form_browser import odoo, page  # noqa: F401 - fixture

LOADING = """<div class="o_action_manager"><p id="state">New</p><p id="toast">Saved</p></div><div class="o_loading_indicator">Loading</div>
<script>%s</script>"""


def expect(page, tmp_path, op, text):
    return dispatch.Dispatcher(odoo(page, tmp_path, {})).execute({"command": "expect", "args": {"op": op, "text": text}})


def after(ms):
    return LOADING % f"setTimeout(() => {{ document.getElementById('state').innerText='Closed'; document.querySelector('.o_loading_indicator').remove(); }}, {ms})"


def test_a_check_waits_until_the_new_value_is_there(page, tmp_path):  # noqa: F811
    page.set_content(after(4000))                                                          # longer than a check looks for a text
    assert expect(page, tmp_path, "text", "Closed")["exit_code"] == 0


def test_what_the_old_screen_still_shows_is_not_reported_as_present(page, tmp_path):  # noqa: F811
    page.set_content(after(1500))
    assert expect(page, tmp_path, "absent", "New")["exit_code"] == 0


def test_a_message_that_goes_away_is_read_while_odoo_is_still_loading(page, tmp_path):  # noqa: F811
    page.set_content(LOADING % "setTimeout(() => document.getElementById('toast').remove(), 1200)")
    assert expect(page, tmp_path, "text", "Saved")["exit_code"] == 0


@pytest.mark.parametrize("loads", [True, False])
def test_a_wrong_value_is_still_a_finding(page, tmp_path, monkeypatch, loads):  # noqa: F811
    monkeypatch.setattr(dispatch, "ANSWER_S", 1)                                             # even when Odoo never finishes
    page.set_content(LOADING % ("" if loads else "document.querySelector('.o_loading_indicator').remove()"))
    assert expect(page, tmp_path, "text", "Closed")["exit_code"] == 1


def run(page, tmp_path, op, args):
    verb, _, leaf = op.partition(".")
    return dispatch.Dispatcher(odoo(page, tmp_path, {})).execute({"command": verb, "args": {**args, "op": leaf} if leaf else args})


def test_a_save_odoo_answers_late_is_a_save(page, tmp_path):  # noqa: F811
    page.set_content("""<div class="o_action_manager"><div class="o_form_view"><button class="o_form_button_save" onclick="slow()">Save</button></div></div>
    <script>function slow(){ const l=document.createElement('div'); l.className='o_loading_indicator'; l.innerText='Loading'; document.body.append(l);
    setTimeout(()=>{ document.querySelector('.o_form_button_save').remove(); l.remove(); }, 13500); }</script>""")
    reply = run(page, tmp_path, "save", {})
    assert reply["exit_code"] == 0, reply["message"]                                         # the settle and four seconds were over long before


def test_a_filter_sent_twice_stays_on(page, tmp_path, monkeypatch):  # noqa: F811
    seen = []
    dispatcher = dispatch.Dispatcher(odoo(page, tmp_path, {}))
    monkeypatch.setattr(type(dispatcher.o.list), "filter", lambda self, label, **options: seen.append(options))
    page.set_content('<div class="o_action_manager"></div>')
    for args in ({"label": "Archived"}, {"label": "Archived", "enabled": False}):
        dispatcher.execute({"command": "filter", "args": args})
    assert seen == [{"enabled": True}, {"enabled": False}]
