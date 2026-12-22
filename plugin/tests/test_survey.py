import json

from oqa import home, workspace
from oqa.cli import main
from oqa.odoo import constraints, formplan, meta
from oqa.commands import survey
from tests.ui.forms.test_formsim import VIEW, Rpc

SOURCE = '''
from odoo import models, api, _
from odoo.exceptions import ValidationError


class Ticket(models.Model):
    _name = "x.order"
    _sql_constraints = [("ref_unique", "unique(ref)", "The reference must be unique.")]

    @api.constrains("kind", "note")
    def _check_incident(self):
        for rec in self:
            if rec.kind == "service" and not rec.note:
                raise ValidationError(_("A service order needs a note."))
'''


def test_requirements_separate_always_from_conditional_with_the_state_for_the_values_given():
    rows = {r["field"]: r for r in formplan.plan(Rpc(), "x.order", VIEW, [])["requirements"]}
    assert rows["kind"]["always"] and rows["urgent"]["always"] and rows["kind"]["expression"] is None
    assert not rows["partner_id"]["always"] and rows["partner_id"]["expression"] == "kind == 'service'"
    assert "state" not in rows                                        # a field the view never requires is not listed
    service = {r["field"]: r for r in formplan.plan(Rpc(), "x.order", VIEW, [("kind", "service")])["requirements"]}
    assert service["partner_id"]["required_now"] and not service["partner_id"]["empty"]      # Odoo's onchange filled it
    assert service["note"]["required_now"] and service["note"]["empty"]
    goods = {r["field"]: r for r in formplan.plan(Rpc(), "x.order", VIEW, [("kind", "goods")])["requirements"]}
    assert not goods["partner_id"]["required_now"]


def test_python_constraints_are_found_without_importing_odoo(tmp_path):
    (tmp_path / "mod").mkdir()
    (tmp_path / "mod" / "models.py").write_text(SOURCE, encoding="utf-8")
    found = constraints.scan(tmp_path, ["x.order"])["x.order"]
    assert found["sql"] == [{"name": "ref_unique", "rule": "unique(ref)", "message": "The reference must be unique."}]
    assert found["python"][0]["fields"] == ["kind", "note"] and "A service order needs a note." in found["python"][0]["messages"]
    assert constraints.scan(tmp_path, ["other.model"]) == {}


def test_survey_covers_every_view_type_the_action_has(ready_home, odoo, tmp_path, monkeypatch, capsys):
    workspace.create("rtd", odoo.url, "demo", "admin", "secret")
    (tmp_path / "src").mkdir()
    (tmp_path / "src" / "models.py").write_text(SOURCE, encoding="utf-8")
    screen = {"model": "x.order", "view_modes": ["calendar", "kanban", "form"], "default_view": "calendar", "new_visible": ["kind"],
              "views": {"form": {**VIEW, "buttons": [{"name": "action_confirm", "label": "Confirm", "type": "object", "invisible": "state == 'sale'"}],
                                 "notebooks": [{"name": "", "pages": [{"name": "lines", "label": "Lines", "fields": [{"name": "line_ids"}]}]}], "filters": []},
                        "calendar": {"fields": [{"name": "kind", "label": "Kind"}], "buttons": [], "filters": [], "notebooks": [],
                                     "attrs": {"date_start": "start", "mode": "week"}},
                        "kanban": {"fields": [{"name": "kind", "label": "Kind"}], "buttons": [], "filters": [], "notebooks": [], "attrs": {"quick_create": "false"}},
                        "search": {"fields": [{"name": "kind", "label": "Kind"}], "buttons": [], "notebooks": [],
                                   "filters": [{"name": "mine", "label": "Mine", "group_by": False}, {"name": "by_kind", "label": "Kind", "group_by": True}]}}}
    monkeypatch.setattr("oqa.odoo.sitemap.screen", lambda *a, **k: screen)
    monkeypatch.setattr("oqa.commands.survey.action_defaults", lambda rpc, xmlid: {})
    monkeypatch.setattr("oqa.commands.survey.formplan.FormSim", __import__("oqa.odoo.formsim", fromlist=["FormSim"]).FormSim)
    monkeypatch.setattr("oqa.workspace.rpc", lambda *a, **k: Rpc())
    assert main(["survey", "x.action", "--ws", "rtd", "--source", str(tmp_path / "src")]) == 0
    out = capsys.readouterr().out
    for expected in ("== calendar view", "date_start=start, mode=week", "== kanban view", "quick_create=false", "== search view", "  filters:\n    mine  'Mine'", "  group by:\n    by_kind  'Kind'",
                     "button action_confirm", "tab lines", "always required: kind, urgent, line_ids", "required when partner_id",
                     "ref_unique", "_check_incident on kind, note", "A service order needs a note."):
        assert expected in out, expected
    saved = home.read_json(home.workspace_dir("rtd") / "surveys" / "x.action.json")
    assert saved["model"] == "x.order" and set(saved["views"]) == {"form", "calendar", "kanban", "search"}


def test_a_form_the_simulation_cannot_open_is_noted_not_fatal(monkeypatch):
    monkeypatch.setattr("oqa.commands.survey.formplan.plan", lambda *a, **k: (_ for _ in ()).throw(TypeError("unhashable type: 'list'")))
    monkeypatch.setattr("oqa.commands.survey.action_defaults", lambda rpc, xmlid: {})
    rows, note = survey._form_requirements(None, "x.action", "x.order", {})
    assert rows == [] and "form simulation unavailable: TypeError" in note


def test_form_required_prints_three_groups_and_json(ready_home, odoo, monkeypatch, capsys):
    workspace.create("rtd", odoo.url, "demo", "admin", "secret")
    monkeypatch.setattr("oqa.odoo.sitemap.screen", lambda *a, **k: {"model": "x.order", "views": {"form": VIEW}})
    monkeypatch.setattr("oqa.commands.form.action_defaults", lambda rpc, xmlid: {})
    monkeypatch.setattr("oqa.workspace.rpc", lambda *a, **k: Rpc())
    assert main(["form", "required", "x.action", "--ws", "rtd", "--set", "kind=service"]) == 0
    out = capsys.readouterr().out
    missing = next(line for line in out.splitlines() if line.startswith("Still missing before save:"))
    assert "Always required:" in out and "REQUIRED now" in out and "note" in missing
    assert main(["--json", "form", "required", "x.action", "--ws", "rtd"]) == 0
    data = json.loads(capsys.readouterr().out)
    assert {r["field"] for r in data["always"]} >= {"kind", "urgent"} and any(r["field"] == "partner_id" for r in data["conditional"])


SEARCH = """<search><field name="name" string="{name}"/><filter string="{old}" name="inactive" domain="[('active', '=', False)]"/>
<filter string="{mine}" domain="[('user_id', '=', uid)]"/><filter string="{kind}" name="by_kind" context="{{'group_by': 'kind'}}"/></search>"""
WORDS = {"en_US": {"name": "Name", "old": "Archived", "mine": "Mine", "kind": "Kind"}, "ja_JP": {"name": "名称", "old": "アーカイブ済", "mine": "自分", "kind": "種類"}}


class TwoLanguages:
    def __init__(self, code="ja_JP"):
        self.code = code

    def in_lang(self, code):
        return TwoLanguages(code)

    def search_read(self, model, domain, fields):
        return [{"code": "ja_JP"}, {"code": "en_US"}]


def test_survey_names_filters_and_groups_in_every_active_language_with_their_condition(monkeypatch):
    def screen(rpc, xmlid):
        return {"views": {"search": meta.parse_arch(SEARCH.format(**WORDS[rpc.code]), {}, "search")}}

    monkeypatch.setattr("oqa.commands.survey.meta.screen", screen)
    view = survey._view_summary(screen(TwoLanguages(), "x")["views"]["search"])
    assert survey._add_labels(TwoLanguages(), "x", {"search": view}) == ""
    assert survey._search_lines(view) == [
        "  filters:", "    inactive  en_US 'Archived' / ja_JP 'アーカイブ済'  domain [('active', '=', False)]",
        "    (no name)  en_US 'Mine' / ja_JP '自分'  domain [('user_id', '=', uid)]",
        "  group by:", "    by_kind  en_US 'Kind' / ja_JP '種類'  field kind",
        "  search fields:", "    name  en_US 'Name' / ja_JP '名称'"]


def test_survey_still_works_when_the_languages_cannot_be_read():
    view = {"fields": [], "buttons": [], "filters": []}
    assert "one language only" in survey._add_labels(object(), "x", {"search": view})
    assert survey._search_lines(view) == ["  filters: none", "  group by: none (only Odoo's Custom Group)", "  search fields: none"]
