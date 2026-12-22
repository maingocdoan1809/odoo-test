"""Numbers are read the way the signed-in user's language writes them, and a hidden copy of a text never hides a visible one."""
import pytest

from oqa.ui.errors import ExpectFailed, number_on_screen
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
