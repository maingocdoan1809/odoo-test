"""Capture top-of-form context when a check scrolls down a long Odoo form."""
from .location import describe

_SCROLL_INFO = """() => {
    const form = document.querySelector('.o_form_view');
    const scroller = document.querySelector('.o_content');
    if (!form || !scroller || scroller.scrollTop <= 80) return null;
    return scroller.scrollTop;
}"""

_SET_SCROLL = "top => { const s = document.querySelector('.o_content'); if (s) s.scrollTop = top; }"


def capture_form_header(o):
    """If the active form was scrolled past its header, capture the top of the form once per (step, url)."""
    if o.current is None:
        return None
    seen = getattr(o, "_header_shots", None)
    if seen is None:
        seen = o._header_shots = set()
    key = (o.current["n"], getattr(o.page, "url", ""))
    if key in seen:
        return None
    try:
        prev_top = o.page.evaluate(_SCROLL_INFO)
    except Exception:
        return None
    if not prev_top:
        return None
    seen.add(key)
    try:
        o.page.evaluate(_SET_SCROLL, 0)
        return o.shot(f"Form header: {describe(o.where())}")
    except Exception:
        return None
    finally:
        try:
            o.page.evaluate(_SET_SCROLL, prev_top)
        except Exception:
            pass
