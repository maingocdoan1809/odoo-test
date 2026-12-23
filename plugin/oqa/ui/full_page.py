"""One picture of everything a screen holds, the part you have to scroll to included.

Odoo scrolls a box inside the window, not the document, so Playwright's `full_page` sees one screen only. The window is not made taller either:
charts size themselves to it, and the picture would show a layout the user never sees. The box is scrolled instead and the new strips are glued
under the first screen. Only the box with the most to scroll is followed.
"""
import io

MOST_SCREENS = 20
FIND = """() => {
    const hidden = e => e.scrollHeight - e.clientHeight;
    const boxes = [...document.querySelectorAll('body *')].filter(e => hidden(e) > 5 && /auto|scroll/.test(getComputedStyle(e).overflowY));
    const page = document.scrollingElement;
    if (hidden(page) > 5) boxes.push(page);
    return boxes.sort((a, b) => hidden(b) - hidden(a))[0] || null;
}"""
MEASURE = """e => {
    const r = e === document.scrollingElement ? {x: 0, y: 0, width: innerWidth} : e.getBoundingClientRect();
    return {x: r.x, y: r.y + e.clientTop, width: Math.min(r.width, innerWidth - r.x), height: Math.min(e.clientHeight, innerHeight - r.y), total: e.scrollHeight, at: e.scrollTop};
}"""
SCROLL = "(e, top) => new Promise(done => { e.scrollTop = top; requestAnimationFrame(() => requestAnimationFrame(() => done(e.scrollTop))); })"


def picture(page) -> bytes:
    """PNG of the screen with what its main scrolling box hides below. The box is left where it was."""
    from PIL import Image

    box = page.evaluate_handle(FIND).as_element()
    if box is None:
        return page.screenshot(type="png")
    start = box.evaluate(MEASURE)
    height = int(start["height"])
    try:
        box.evaluate(SCROLL, 0)
        first = Image.open(io.BytesIO(page.screenshot(type="png")))
        strips, seen = [], height
        while seen < start["total"] and len(strips) < MOST_SCREENS:
            top = box.evaluate(SCROLL, seen)
            new = int(min(height, top + height - seen))
            if new <= 0:
                break
            clip = {"x": start["x"], "y": start["y"] + height - new, "width": start["width"], "height": new}
            strips.append(Image.open(io.BytesIO(page.screenshot(type="png", clip=clip))))
            seen += new
    finally:
        box.evaluate(SCROLL, start["at"])
    scale = first.width / page.evaluate("innerWidth")
    whole = Image.new("RGB", (first.width, first.height + sum(s.height for s in strips)), "white")
    whole.paste(first, (0, 0))
    y = first.height
    for strip in strips:
        whole.paste(strip, (round(start["x"] * scale), y))
        y += strip.height
    out = io.BytesIO()
    whole.save(out, "PNG")
    return out.getvalue()
