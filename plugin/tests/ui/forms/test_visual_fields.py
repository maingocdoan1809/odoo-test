from unittest.mock import MagicMock, call

import pytest

from oqa.ui.listview import ListView
from oqa.ui.record_views import CARD_COLORS
from oqa.ui.visual_fields import COLOR_CURRENT, VisualFields


def test_favorite_click_is_idempotent_and_reads_the_icon_after_clicking():
    fields = VisualFields()
    fields.o, widget, icon, button = (MagicMock() for _ in range(4))
    icon.get_attribute.side_effect = ["fa-star-o", "fa-star", "fa-star"]
    fields.o.visible.side_effect = [[icon], [button], [icon], [icon]]

    fields._set_favorite(widget, True)
    fields._set_favorite(widget, True)

    fields.o._click_target.assert_called_once_with(button)


def test_color_may_be_selected_by_rendered_label_and_is_verified_after_clicking():
    fields = VisualFields()
    fields.o, widget, toggle, blue, current = (MagicMock() for _ in range(5))
    toggle.get_attribute.side_effect = {"aria-label": "No color", "data-color": "0"}.get
    blue.get_attribute.side_effect = {"aria-label": "Blue", "data-color": "8"}.get
    current.get_attribute.side_effect = blue.get_attribute.side_effect
    fields.o.visible.side_effect = [[toggle], [toggle], [toggle], [blue], [current]]

    fields._set_color("color", widget, "Blue")

    assert fields.o._click_target.call_args_list == [call(toggle), call(blue)]
    fields.o.visible.assert_called_with(COLOR_CURRENT, widget, timeout=0)


@pytest.mark.parametrize(("src", "wanted"), [
    ("http://localhost:8069/web/static/img/placeholder.png", {"present": False, "width": None, "height": None}),
    ("http://localhost:8069/web/image/product.template/45/image_128", {"present": True, "width": 48, "height": 32}),
])
def test_image_info_distinguishes_the_placeholder_from_an_uploaded_image(src, wanted):
    fields = VisualFields()
    fields.o, image = MagicMock(), MagicMock()
    fields._image_widget = MagicMock()
    fields._visual_one = MagicMock(return_value=image)
    image.evaluate.return_value = (src, 48, 32)

    assert fields.image_info("image_1920") == wanted
    fields.o.page.wait_for_function.assert_called_once()


def test_kanban_palette_reads_only_the_current_card_menu_and_avoids_reapplying_color():
    o, menu_context, blue = MagicMock(), MagicMock(), MagicMock()
    view = ListView(o)
    view._kanban_card_menu = MagicMock(return_value=menu_context)
    menu = menu_context.__enter__.return_value
    blue.get_attribute.side_effect = {"aria-label": "Blue", "class": "rounded-circle active"}.get
    o.visible.return_value = [blue]

    assert view.kanban_color_options("Department", group="West") == [{"label": "Blue", "selected": True}]
    view.kanban_set_color("Department", "Blue", group="West")

    assert view._kanban_card_menu.call_args_list == [call("Department", "West")] * 2
    assert o.visible.call_args_list == [call(CARD_COLORS, menu, timeout=0)] * 2
    o._click_target.assert_not_called()
