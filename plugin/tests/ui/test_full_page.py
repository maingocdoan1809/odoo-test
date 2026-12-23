import io

from PIL import Image
from playwright.sync_api import sync_playwright

from oqa.ui.full_page import picture

PAGE = """<body style="margin:0"><div style="height:40px;background:#000"></div>
<div id="box" style="height:260px;overflow-y:auto"><div style="height:600px;background:#0f0"></div><div style="height:100px;background:#f00"></div></div></body>"""


def shoot(html):
    with sync_playwright() as playwright:
        browser = playwright.chromium.launch()
        page = browser.new_page(viewport={"width": 400, "height": 300})
        page.set_content(html)
        data = picture(page)
        at = page.evaluate("() => document.getElementById('box')?.scrollTop")
        browser.close()
    return Image.open(io.BytesIO(data)).convert("RGB"), at


def test_the_hidden_part_of_the_scrolling_box_is_in_the_picture():
    image, at = shoot(PAGE)
    assert image.size == (400, 740)                      # the 40 above the box and all 700 inside it
    assert image.getpixel((200, 600)) == (0, 255, 0)
    assert image.getpixel((200, 735)) == (255, 0, 0)
    assert at == 0


def test_a_screen_with_nothing_to_scroll_is_one_screen():
    image, _ = shoot("<p>short</p>")
    assert image.size == (400, 300)
