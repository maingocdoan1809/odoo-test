"""The explanation under a picture of a check: the numbers of its outlines, the verdict and what was compared.

The strip is drawn by the browser, so Japanese and Vietnamese text show as on screen, then pasted below the picture: it hides nothing.
"""
import io
import re

from PIL import Image

LIMIT = 600          # characters: a longer message is in the report

_DRAW = """([text, color]) => {
  const box = document.createElement('div');
  box.id = '__oqa_legend'; box.setAttribute('aria-hidden', 'true'); box.textContent = text;
  box.style.cssText = 'position:fixed;left:0;top:0;box-sizing:border-box;width:' + window.innerWidth + 'px;z-index:2147483647;' +
    'background:#fff;border-top:3px solid ' + color + ';color:' + color + ';font:700 15px/22px sans-serif;padding:8px 16px;' +
    'white-space:pre-wrap;overflow-wrap:anywhere;';
  document.documentElement.appendChild(box);
  return {width: window.innerWidth, height: Math.min(Math.ceil(box.getBoundingClientRect().height), window.innerHeight)};
}"""


def words(caption, ok, outlines) -> str:
    """`1, 2  ✓ OK — ...`"""
    error = caption.startswith("ERROR")
    said = re.sub(r"^(FAIL|ERROR)\b:?\s*|\s*✓", "", caption) if not ok else caption.replace(" ✓", "")
    verdict = "✓ OK" if ok else "✗ ERROR" if error else "✗ FAIL"
    numbers = ", ".join(str(n) for n in range(1, outlines + 1))
    return f"{numbers}  {verdict} — {said[:LIMIT]}".strip()


def below(page, picture, text, color) -> bytes:
    """`picture` (PNG) with `text` in a strip under it."""
    try:
        clip = {"x": 0, "y": 0, **page.evaluate(_DRAW, [text, color])}
        strip = page.screenshot(type="png", clip=clip)
    finally:
        page.evaluate("() => document.getElementById('__oqa_legend')?.remove()")
    top, bottom = Image.open(io.BytesIO(picture)), Image.open(io.BytesIO(strip))
    both = Image.new("RGB", (top.width, top.height + bottom.height), "white")
    both.paste(top, (0, 0))
    both.paste(bottom, (0, top.height))
    out = io.BytesIO()
    both.save(out, "PNG")
    return out.getvalue()
