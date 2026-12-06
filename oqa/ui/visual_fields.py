"""Read and operate Odoo's color, favorite and image widgets."""
from urllib.parse import urlsplit

from .errors import ToolError, norm

COLOR_BUTTON = ".o_colorlist button[data-color]"
COLOR_CURRENT = f"{COLOR_BUTTON}:is(.o_colorlist_toggler, .active)"
FAVORITE_ICON = ".o_favorite i.fa:is(.fa-star, .fa-star-o)"


class VisualFields:
    def _read_visual(self, name, widget, classes):
        if "o_field_boolean_favorite" in classes:
            return self._favorite_state(widget)
        if "o_field_color_picker" in classes:
            return self._color_info(self._visual_one(f"{name} selected color", COLOR_CURRENT, widget))["label"]
        if "o_field_statinfo" in classes:
            value = widget.locator(".o_stat_value:visible")
            if value.count():
                return value.first.inner_text()
        if "o_field_statusbar" in classes:
            current = widget.locator(".o_arrow_button_current:visible, [aria-current=step]:visible")
            if current.count():
                return current.first.inner_text()

    def _visual_one(self, field, selector, widget, *, timeout=0):
        o = self.o
        matches = o.visible(selector, widget, timeout=timeout)
        if len(matches) != 1:
            raise ToolError(f"Expected one {field} control, found {len(matches)}.", o.diagnose())
        return matches[0]

    def _favorite_state(self, widget):
        icon = self._visual_one("favorite icon", FAVORITE_ICON, widget)
        return "fa-star" in (icon.get_attribute("class") or "").split()

    def _set_favorite(self, widget, enabled):
        o = self.o
        if type(enabled) is not bool:
            raise ToolError("A favorite widget requires True or False.")
        if self._favorite_state(widget) == enabled:
            return
        button = self._visual_one("editable favorite", ".o_favorite:not(.o_disabled) a", widget)
        o.shot(f"{'Add to' if enabled else 'Remove from'} favorites", [button])
        o._click_target(button)
        o.settle()
        if self._favorite_state(widget) != enabled:
            raise ToolError("The favorite widget did not change state.", o.diagnose())

    @staticmethod
    def _color_info(button):
        return {"label": norm(button.get_attribute("aria-label") or button.get_attribute("title")),
                "value": int(button.get_attribute("data-color"))}

    def _color_buttons(self, name, widget):
        o = self.o
        toggles = o.visible(".o_colorlist_toggler[data-color]", widget, timeout=0)
        if toggles:
            o._click_target(self._visual_one(f"{name} palette toggle", ".o_colorlist_toggler[data-color]", widget))
        return o.visible(f"{COLOR_BUTTON}:not(.o_colorlist_toggler)", widget, timeout=1)

    def color_options(self, name):
        """Open an editable color field and read the palette's labels and values."""
        widget = self.widget(name)
        self._visual_one(f"{name} selected color", COLOR_CURRENT, widget)
        return [self._color_info(button) for button in self._color_buttons(name, widget)]

    def _set_color(self, name, widget, value):
        o = self.o
        field = "value" if type(value) is int else "label"
        wanted = value if type(value) is int else norm(value)
        current = self._visual_one(f"{name} selected color", COLOR_CURRENT, widget)
        if self._color_info(current)[field] == wanted:
            return
        matches = [button for button in self._color_buttons(name, widget)
                   if self._color_info(button)[field] == wanted and button.is_enabled()]
        if len(matches) != 1:
            raise ToolError(f"Expected one enabled color {value!r} in {name!r}.", o.diagnose())
        o.shot(f"Select color {value} in {name}", matches)
        o._click_target(matches[0])
        o.settle()
        current = self._visual_one(f"{name} selected color", COLOR_CURRENT, widget)
        if self._color_info(current)[field] != wanted:
            raise ToolError(f"Color {value!r} was not selected in {name!r}.", o.diagnose())

    def _image_widget(self, name, *, editable=False):
        widget = self.widget(name, for_read=not editable)
        if "o_field_image" not in (widget.get_attribute("class") or "").split():
            raise ToolError(f"{name!r} is not rendered as an Odoo image widget.", self.o.diagnose())
        return widget

    def image_info(self, name):
        """Read whether the widget displays an image and its rendered file dimensions."""
        o = self.o
        widget = self._image_widget(name)
        image = self._visual_one(f"{name} image", "img", widget)
        image.scroll_into_view_if_needed(timeout=3000)
        o.page.wait_for_function("image => image.complete && image.naturalWidth > 0",
                                 arg=image.element_handle(), timeout=5000)
        src, width, height = image.evaluate("img => [img.currentSrc, img.naturalWidth, img.naturalHeight]")
        present = not urlsplit(src).path.endswith("/web/static/img/placeholder.png")
        return {"present": present, "width": width if present else None, "height": height if present else None}

    def clear_image(self, name):
        """Clear a populated image using the widget's own Clear control."""
        o = self.o
        widget = self._image_widget(name, editable=True)
        if not self.image_info(name)["present"]:
            return
        button = self._visual_one(f"{name} image Clear", ".o_image_uploader_container .o_clear_file_button", widget)
        o.shot(f"Clear image {name}", [button])
        o._click_target(button)
        o.settle()
        if self.image_info(name)["present"]:
            raise ToolError(f"Image {name!r} remained visible after clearing.", o.diagnose())
