"""Live Code Mode (EXEC): run a small exploratory Python snippet on the open browser before writing/fixing the full script.

Results are exploratory only (never count as PASS evidence); the final script still goes through lint, execution, and replay.
"""
import ast
import io
import re
from contextlib import redirect_stdout

from ..ui.location import describe

MAX_EXEC_TURNS = 6
_FENCED = re.compile(r"(?is)^\s*EXEC\b[^\n]*\n+```(?:python|py)?\s*\n(.*?)\n```")
_INLINE = re.compile(r"(?im)^\s*EXEC:\s*(\S.+)$")


def parse_exec(answer):
    """Extract an exploratory Python snippet from an `EXEC` answer, or None if the answer is not EXEC."""
    text = str(answer or "")
    m = _FENCED.search(text)
    if m:
        return m.group(1).strip()
    m = _INLINE.search(text)
    if m and "def test(" not in text:
        return m.group(1).strip()
    return None


def run_snippet(live, snippet):
    """Execute `snippet` inside `live.ns` (o, data, re, datetime) on the open browser; capture stdout, value, and errors."""
    buf = io.StringIO()
    value = None
    error = None
    try:
        tree = ast.parse(snippet, filename="<exec>", mode="exec")
        last_expr = None
        if tree.body and isinstance(tree.body[-1], ast.Expr):
            last_expr = ast.Expression(tree.body.pop().value)
        with redirect_stdout(buf):
            if tree.body:
                exec(compile(tree, "<exec>", "exec"), live.ns)
            if last_expr is not None:
                value = eval(compile(last_expr, "<exec>", "eval"), live.ns)
    except Exception as err:  # noqa: BLE001 - exploratory snippet errors are returned to the agent
        error = f"{type(err).__name__}: {err}"
    try:
        where = describe(live.o.where())
    except Exception:
        where = ""
    out = {"ok": error is None, "location": where, "stdout": buf.getvalue()[:4000]}
    if value is not None:
        out["value"] = repr(value)[:2000]
    if error:
        out["error"] = error[:1200]
    return out
