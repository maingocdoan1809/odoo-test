"""Keyboard and mouse pointer checks: key presses and hover tooltips."""
import time

from .errors import ExpectFailed, ToolError, holds, norm
from .expect import FIND_S

TOOLTIP = ".o-tooltip, .o_popover.o-popover--tooltip, .tooltip-inner, .o-tooltip--string"
FOCUSED = """() => {
  const e = document.activeElement;
  if (!e || e === document.body) return "";
  const field = e.closest("[name]");
  return [e.tagName.toLowerCase(), field && field.getAttribute("name"), (e.getAttribute("aria-label") || e.innerText || e.placeholder || "").trim().slice(0, 60)]
    .filter(Boolean).join(" | ");
}"""


class Pointer:
    """Mixed into Odoo."""

    def press(self, key, times=1):
        """Press a key and say what has the focus after each press."""
        focused = []
        for _ in range(times):
            self.page.keyboard.press(key)
            self.settle()
            focused.append(self.page.evaluate(FOCUSED))
        self.shot(f"Press {key} x{times}")
        return focused

    def expect_tooltip(self, text, contains):
        """Hover the element showing `text` and check what its tooltip says."""
        targets = self.scope().get_by_text(text, exact=False)
        target = next((targets.nth(i) for i in range(min(targets.count(), 10)) if targets.nth(i).is_visible()), None)
        if not target:
            raise ToolError(f"Nothing visible shows {text!r} to hover.", self.diagnose())
        target.hover(timeout=3000)
        end, shown = time.time() + FIND_S, []
        while time.time() < end:
            tips = self.visible(TOOLTIP, self.page, timeout=0)
            shown = [norm(tip.inner_text()) for tip in tips]
            hit = [tip for tip, words in zip(tips, shown) if holds(words, norm(contains), lambda: self._separators())]
            if hit:
                self._check("tooltip", f"tooltip of {text!r} shows the expected text", hit[:1], expected=contains)
                return
            self.page.wait_for_timeout(100)
        raise ExpectFailed(f"The tooltip of {text!r} does not show {contains!r}", contains, " / ".join(shown) or "no tooltip")
