"""Share the writing of scripts between sub-agents, when the user allows them: more writers only when there is enough work, never more than three."""
from math import ceil

MAX_WRITERS = 3
PER_WRITER = 40          # cases one agent writes comfortably; below that a second one costs more context than it saves


def writers(count, allowed=MAX_WRITERS) -> int:
    """`allowed` is what the user agreed to. One writer is the main agent itself."""
    return min(MAX_WRITERS, max(1, allowed), max(1, ceil(count / PER_WRITER))) if count else 0


def split(cases, allowed=MAX_WRITERS) -> list[list[dict]]:
    """Groups of cases of about the same size. A sheet stays together (its cases share screens and data) unless it is far too large for one writer."""
    count = writers(len(cases), allowed)
    if not count:
        return []
    fair = len(cases) / count
    blocks = []
    for sheet in dict.fromkeys(c["sheet"] for c in cases):
        rows = [c for c in cases if c["sheet"] == sheet]
        parts = max(1, round(len(rows) / fair)) if len(rows) > 1.25 * fair else 1
        size = ceil(len(rows) / parts)
        blocks += [rows[i:i + size] for i in range(0, len(rows), size)]
    groups = [[] for _ in range(count)]
    for block in sorted(blocks, key=len, reverse=True):
        min(groups, key=len).extend(block)
    return [sorted(g, key=cases.index) for g in groups if g]
