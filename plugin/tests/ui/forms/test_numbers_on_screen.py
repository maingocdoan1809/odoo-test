"""Numbers are read the way the signed-in user's language writes them, and a hidden copy of a text never hides a visible one."""
import pytest

from oqa.ui.data import Data
from oqa.ui.errors import ExpectFailed, holds, number_on_screen
from tests.ui.forms.test_form_browser import odoo, page  # noqa: F401 - fixture
from tests.ui.forms.test_form_realistic import SaleRpc

VI, EN, FR = (",", "."), (".", ","), (",", "\u202f")


@pytest.mark.parametrize("text,language,value", [
    ("1,5", VI, 1.5), ("1.000", VI, 1000), ("1.500,00", VI, 1500), ("-1.234.567,8", VI, -1234567.8), ("1500.00", VI, 1500), ("10.5", VI, 10.5),
    ("1,5", EN, None), ("1,500.00", EN, 1500), ("1.000", EN, 1), ("1 000", EN, 1000), ("1,50,000", EN, 150000),
    ("1\u202f234,5", FR, 1234.5), ("Draft", EN, None), ("", EN, None), ("10/12/2025", VI, None)])
def test_a_number_is_read_in_the_language_of_the_screen(text, language, value):
    assert number_on_screen(text, *language) == value


class LangRpc(SaleRpc):
    def __init__(self, decimal_point, thousands_sep):
        super().__init__()
        self.user_context, self.row = {"lang": "vi_VN"}, {"decimal_point": decimal_point, "thousands_sep": thousands_sep}

    def search_read(self, model, *args, **kwargs):
        return [self.row] if model == "res.lang" else []


def field(page, tmp_path, shown, language):
    page.set_content(f'<div class="o_form_view"><div class="o_field_widget" name="amount"><span>{shown}</span></div></div>')
    o = odoo(page, tmp_path, {})
    o.rpc = LangRpc(*language)
    return o


@pytest.mark.parametrize("shown,equals,language", [("1.500,00", "1500", VI), ("1.500,00 ₫", 1500, VI), ("1,5", 1.5, VI), ("1,500.00", "1500", EN)])
def test_the_same_number_written_another_way_passes(page, tmp_path, shown, equals, language):
    field(page, tmp_path, shown, language).expect_field("amount", equals=equals)


@pytest.mark.parametrize("shown,equals,language", [("1,5", "15", VI), ("1", "1.000", VI), ("1,5", 15, VI), ("1,5", "15", EN)])
def test_another_number_fails(page, tmp_path, shown, equals, language):
    with pytest.raises(ExpectFailed):
        field(page, tmp_path, shown, language).expect_field("amount", equals=equals)


def test_a_visible_text_behind_many_hidden_copies_is_not_absent(page, tmp_path):
    hidden = "<p style='display:none'>Archived</p>" * 12
    page.set_content(f"<div class='o_content'>{hidden}<h1>Archived</h1></div>")
    o = odoo(page, tmp_path, {})
    o.expect_text("Archived")
    with pytest.raises(ExpectFailed):
        o.expect_absent(text="Archived")
    page.set_content(f"<div class='o_content'>{hidden}</div>")
    o.expect_absent(text="Archived")


@pytest.mark.parametrize("text,wanted,language,found", [
    ("Total 900", "900", EN, True), ("900.00", "900", EN, True), ("$ 900.00", "900", EN, True), ("900,00 ₫", "900", VI, True), ("900.", "900", EN, True),
    ("1900", "900", EN, False), ("9001", "900", EN, False), ("1,900.00", "900", EN, False), ("900,000", "900", EN, False), ("900.000", "900", VI, False),
    ("900.50", "900", EN, False), ("-900", "900", EN, False), ("900.50", "900.5", EN, True), ("900.55", "900.5", EN, False), ("900, 100", "900", EN, True),
    ("s00012", "s0001", EN, False), ("s0001 azure", "s0001", EN, True), ("12/22/2026", "12/22", EN, True), ("draft", "raf", EN, True),
    ("Total: 900,000", "Total: 900", EN, False), ("Total: 900.50", "Total: 900", EN, False), ("Total: 900.00", "Total: 900", EN, True),
    ("$900.50", "$900", EN, False), ("-900,000", "-900", EN, False), ("-900.00", "-900", EN, True), ("$-900.00", "900", EN, False), ("TC-900", "900", EN, True),
    ("1'900.00", "900", (".", "'"), False), ("10,20,30", "20", EN, True), ("10,20,30", "20", VI, True), ("12,5", "12", VI, False), ("900.50", "900", VI, False),
    ("1.900.000", "900", EN, False), ("1900 and 900", "900", EN, True), ("15件", "5件", EN, False)])
def test_a_number_is_never_found_inside_a_longer_one(text, wanted, language, found):
    assert holds(text, wanted, lambda: language) is found


@pytest.mark.parametrize("shown,wanted,language", [("900", "900", EN), ("1.500,00", "1.500,00", VI), ("2026/12/22", "2026/12/22", EN)])
def test_the_display_a_testcase_asks_for_passes(page, tmp_path, shown, wanted, language):
    assert field(page, tmp_path, shown, language).expect_field("amount", shown=wanted) == shown


@pytest.mark.parametrize("shown,wanted,language", [("900.0", "900", EN), ("900.00", "900", EN), ("1.500,00", "1,500.00", VI), ("12/22/2026", "2026/12/22", EN)])
def test_the_same_value_displayed_another_way_fails_when_the_display_is_expected(page, tmp_path, shown, wanted, language):
    with pytest.raises(ExpectFailed) as failed:
        field(page, tmp_path, shown, language).expect_field("amount", shown=wanted)
    assert (failed.value.expected, failed.value.actual) == (f"shown as {wanted!r}", shown)


def test_checks_on_text_do_not_take_a_longer_number_for_the_expected_one(page, tmp_path):
    page.set_content("<div class='o_content'><table class='o_list_view'><tbody><tr class='o_data_row'><td>Desk</td><td>1900.00</td></tr></tbody></table></div>")
    o = odoo(page, tmp_path, {})
    o.rpc = LangRpc(*EN)
    o.expect_text("1900")
    o.expect_absent(text="900")
    for check in (lambda: o.expect_text("900"), lambda: o.expect_absent(text="1900")):
        with pytest.raises(ExpectFailed):
            check()


def typed(page, tmp_path, kind, shown, language=EN):
    o = field(page, tmp_path, shown, language)
    o.data = Data(o)
    o.data._lang = {"date_format": "%m/%d/%Y", "time_format": "%H:%M:%S"}
    o.rpc.fields = lambda model: {"amount": {"type": kind}, "lines": {"type": "one2many", "relation": "line"}}
    return o


@pytest.mark.parametrize("kind,shown,check", [
    ("char", "10,20,30", {"contains": "20"}), ("char", "0900", {"equals": "0900"}), ("char", "1900", {"contains": "900"}),
    ("float", "1,900.00", {"equals": "1900"}), ("float", "1,900.00", {"contains": "1900"}), ("monetary", "$ 900.00", {"contains": "900"}),
    ("monetary", "900.00 ¥", {"contains": "¥"}), ("date", "12/22/2026", {"equals": "2026/12/22"}), ("date", "12/22/2026", {"equals": "2026-12-22"}),
    ("datetime", "12/22/2026 09:30:00", {"equals": "2026-12-22 09:30:00"})])
def test_a_field_is_compared_by_its_type(page, tmp_path, kind, shown, check):
    typed(page, tmp_path, kind, shown).expect_field("amount", **check)


@pytest.mark.parametrize("kind,shown,check", [
    ("char", "0900", {"equals": "900"}), ("char", "900.00", {"equals": 900}), ("float", "1,900.00", {"contains": "900"}),
    ("monetary", "$ 900.50", {"contains": "900"}), ("date", "12/22/2026", {"equals": "2026-12-23"}), ("date", "12/22/2026", {"equals": "2026-13-45"})])
def test_another_value_of_the_same_type_fails(page, tmp_path, kind, shown, check):
    with pytest.raises(ExpectFailed):
        typed(page, tmp_path, kind, shown).expect_field("amount", **check)


def test_a_field_in_a_dialog_is_not_given_the_type_of_the_record_behind(page, tmp_path):
    o = typed(page, tmp_path, "char", "")
    page.set_content('<div class="modal o_dialog"><div class="o_form_view"><div class="o_field_widget" name="amount"><span>900.00</span></div></div></div>')
    o.expect_field("amount", equals="900")


@pytest.mark.parametrize("kind,passes", [("char", False), ("float", True)])
def test_a_line_is_compared_by_the_type_of_its_column(page, tmp_path, kind, passes):
    o = typed(page, tmp_path, "char", "")
    o.rpc.fields = lambda model: {"code": {"type": kind}} if model == "line" else {"lines": {"type": "one2many", "relation": "line"}}
    page.set_content("""<div class="o_form_view"><div class="o_field_widget o_field_x2many_list" name="lines">
      <table><tbody><tr class="o_data_row"><td name="code">0900</td></tr></tbody></table></div></div>""")
    if passes:
        o.expect_line("lines", code=900)
    else:
        with pytest.raises(ExpectFailed):
            o.expect_line("lines", code=900)
