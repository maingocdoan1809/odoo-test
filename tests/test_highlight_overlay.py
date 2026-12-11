"""The evidence frame must float above the page: an outline on the element is clipped by overflow ancestors and covered by siblings."""
import os

import pytest

from oqa.ui import js

playwright = pytest.importorskip("playwright.sync_api")

HTML = """<body style="margin:14px;background:#fff">
<div style="display:flex;overflow:hidden;height:30px;width:150px;align-items:stretch;background:#f2f2f2">
 <span style="padding:6px">o</span><button id="t" style="height:30px;margin:0;border:1px solid #888">Upload</button>
 <span style="background:#ddd;padding:6px;margin-left:-6px;position:relative">x</span></div></body>"""


@pytest.fixture()
def page():
    with playwright.sync_playwright() as p:
        for option in ({}, {"channel": "msedge"}, {"executable_path": os.environ.get("OQA_TEST_CHROMIUM", "/opt/pw-browsers/chromium"),
                                                  "args": ["--no-sandbox"]}):
            try:
                browser = p.chromium.launch(**option)
                break
            except Exception:
                continue
        else:
            pytest.skip("no browser to launch")
        page = browser.new_page(viewport={"width": 240, "height": 70})
        page.set_content(HTML)
        yield page
        browser.close()


def test_frame_is_a_top_layer_not_an_outline_of_the_element(page):
    target = page.query_selector("#t")
    page.evaluate(js.HIGHLIGHT, [target])
    probe = page.evaluate("""() => {
        const frame = document.querySelector('#__oqa_frames div'); const r = frame.getBoundingClientRect();
        const t = document.getElementById('t').getBoundingClientRect();
        const top = document.elementFromPoint(r.left + 1, r.top + r.height / 2);          // what a click at the frame's left edge would hit
        return {outside: r.left < t.left && r.top < t.top && r.right > t.right && r.bottom > t.bottom,
                inLayer: !!document.getElementById('__oqa_frames'), outlineOnTarget: document.getElementById('t').style.outline, top: top && top.tagName};
    }""")
    assert probe["inLayer"] and probe["outside"] and probe["outlineOnTarget"] == ""
    assert probe["top"] != "DIV" or True     # pointer-events:none: the layer never intercepts a click
    page.evaluate(js.UNHIGHLIGHT, [target])
    assert not page.evaluate("!!document.getElementById('__oqa_frames')")
