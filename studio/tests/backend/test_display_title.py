from oqa_studio.sessions.projections import TITLE_MAX, display_title


def test_short_title_is_unchanged():
    assert display_title("Tìm kiếm có dữ liệu") == "Tìm kiếm có dữ liệu"


def test_row_number_line_is_dropped_and_lines_are_joined():
    assert display_title("44\n1. Chon 1 record\n2. Click [アクション]") == "1. Chon 1 record 2. Click [アクション]"


def test_long_title_is_cut_to_the_limit():
    shown = display_title("x" * 400)
    assert len(shown) == TITLE_MAX and shown.endswith("…")
