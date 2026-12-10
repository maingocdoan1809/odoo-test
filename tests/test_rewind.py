from types import SimpleNamespace

from oqa.ui import rewind


def test_app_landing_pages_are_not_waited_for_as_views():
    assert all(rewind.landing(u) for u in ("http://x/odoo", "http://x/web", "http://x/odoo/discuss", "http://x/odoo/discuss/"))
    assert not any(rewind.landing(u) for u in ("http://x/odoo/action-12", "http://x/odoo/res.partner/5",
                                                "http://x/odoo/action-account.action_move_out_invoice", "http://x/web#action=5"))


def test_rewinding_to_the_discuss_home_waits_for_the_navbar_not_a_view():
    waited = []
    o = SimpleNamespace(visible=lambda *a, **k: [], settle=lambda: None, form=SimpleNamespace(discard=lambda: None, row=1, row_table=1),
                        page=SimpleNamespace(url="http://x/odoo/action-9", goto=lambda *a, **k: None),
                        _wait_view=lambda *sel: waited.append(sel), where=lambda: {}, model="m", action_xmlid="a")
    rewind.rewind(o, "http://x/odoo/discuss")
    assert waited == [(".o_main_navbar, .o_home_menu",)] and o.model is None and o.action_xmlid is None
