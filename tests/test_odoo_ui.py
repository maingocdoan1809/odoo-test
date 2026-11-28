import pytest
from playwright.sync_api import Error

from oqa import browser
from oqa.odoo_ui import Odoo


def test_odoo_button_stays_in_the_visible_dialog_and_rejects_duplicates():
    with browser.launch() as new_page:
        _, page = new_page()
        page.set_content("""
            <button onclick="document.body.dataset.clicked='background'">Confirm</button>
            <section class="modal" style="display:none"><button>Confirm</button></section>
            <section class="modal"><button onclick="document.body.dataset.clicked='dialog'">Confirm</button></section>
        """)
        odoo = Odoo(page, "http://localhost")
        odoo.button("Confirm").click()
        assert page.locator("body").get_attribute("data-clicked") == "dialog"

        page.locator(".modal:visible").evaluate("dialog => dialog.append(dialog.firstElementChild.cloneNode(true))")
        with pytest.raises(Error, match="strict mode violation"):
            odoo.button("Confirm").click()


def test_odoo_row_rejects_duplicate_visible_records():
    with browser.launch() as new_page:
        _, page = new_page()
        page.set_content("""
            <div id="hidden-record" class="o_data_row" style="display:none">Test record</div>
            <div class="o_data_row" onclick="document.body.dataset.clicked='yes'">Test record</div>
        """)
        odoo = Odoo(page, "http://localhost")
        odoo.row("Test record").click()
        assert page.locator("body").get_attribute("data-clicked") == "yes"

        page.locator("#hidden-record").evaluate("row => row.style.display = 'block'")
        with pytest.raises(Error, match="strict mode violation"):
            odoo.row("Test record").click()
