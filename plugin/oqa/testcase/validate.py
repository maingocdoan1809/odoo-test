"""Check an analysis against the workbook it came from. Returns every problem at once, so one round fixes them all."""
import re

from openpyxl.utils.cell import range_boundaries
from pydantic import ValidationError

from .schema import Analysis

NUMBERED = re.compile(r"^\s*\d+\s*[.)]\s", re.M)
SENTENCES = re.compile(r"[^\W\d_][.;]\s+(?=[^\W\d_])")     # a full stop or semicolon between two statements, not "1. " or "10.5"
MAX_PROBLEMS = 25


def squash(text) -> str:
    return " ".join(str(text).split())


def _box(ref):
    """(sheet, (c1, r1, c2, r2)) of `Sheet!A1` or `Sheet!A1:B3`, or None when it does not parse."""
    sheet, _, cells = ref.rpartition("!")
    try:
        return sheet.strip("'"), range_boundaries(cells)
    except (ValueError, TypeError):
        return None


def _overlap(a, b):
    return a[0] <= b[2] and b[0] <= a[2] and a[1] <= b[3] and b[1] <= a[3]


class Cells:
    """The text under a reference, from `cells.json`. A merged block answers for every cell it covers."""

    def __init__(self, book):
        self.entries = [(sheet["name"], range_boundaries(cell["ref"]), cell["text"])
                        for sheet in book["sheets"] for cell in sheet["cells"]]
        self.sheets = {sheet["name"] for sheet in book["sheets"]}

    def text(self, ref):
        box = _box(ref)
        if not box or box[0] not in self.sheets or None in box[1]:
            return None
        return "\n".join(text for sheet, other, text in self.entries if sheet == box[0] and _overlap(box[1], other))

    def missing_lines(self, sources):
        """Check numbered lists in a single source cell, including references inside a merged cell."""
        groups = {}
        for source in sources:
            box = _box(source.ref)
            if not box or None in box[1]:
                continue
            matches = [entry for entry in self.entries if entry[0] == box[0] and _overlap(box[1], entry[1])]
            if len(matches) == 1:
                groups.setdefault(matches[0], []).append(source)
        for (_, _, text), refs in groups.items():
            markers = list(NUMBERED.finditer(text))
            if len(markers) < 2:
                continue
            parts = [text[m.start():markers[i+1].start() if i+1 < len(markers) else None] for i, m in enumerate(markers)]
            for line in parts:
                if not any(squash(src.quote) and squash(src.quote) in squash(line) for src in refs):
                    yield f"{refs[0].ref}: missing numbered line {squash(line)[:90]!r}"


def _check_source(problems, where, source, cells):
    text = cells.text(source.ref)
    if text is None:
        problems.append(f"{where}: ref {source.ref!r} is not a cell or range of an existing sheet (write Sheet!D5 or Sheet!D5:D9)")
    elif not text:
        problems.append(f"{where}: ref {source.ref!r} points at empty cells")
    elif not squash(source.quote) or squash(source.quote) not in squash(text):
        problems.append(f"{where}: quote not found in {source.ref}. Copy the words exactly as in the cell: {squash(source.quote)[:60]!r}")


def validate(data, book, ws, analysis_id) -> Analysis:
    """The parsed Analysis, or an exception with every problem found."""
    try:
        analysis = Analysis.model_validate(data)
    except ValidationError as error:
        raise ValueError("\n".join(f"{'.'.join(map(str, e['loc']))}: {e['msg']}" for e in error.errors()[:MAX_PROBLEMS])) from error
    problems = []
    if analysis.id != analysis_id:
        problems.append(f"id is {analysis.id!r}, expected {analysis_id!r}")
    if analysis.workspace != ws:
        problems.append(f"workspace is {analysis.workspace!r}, expected {ws!r}")
    if (analysis.source.file, analysis.source.sha256) != (book["file"], book["sha256"]):
        problems.append("source does not match the workbook that was read (file name or sha256)")
    cells, seen = Cells(book), set()
    for case in analysis.cases:
        if case.id in seen:
            problems.append(f"case {case.id}: duplicate id")
        seen.add(case.id)
        problems += _case_problems(case, cells)
    if problems:
        raise ValueError("\n".join(problems[:MAX_PROBLEMS]) + (f"\n... and {len(problems) - MAX_PROBLEMS} more" if len(problems) > MAX_PROBLEMS else ""))
    return analysis


def _case_problems(case, cells):
    problems, label = [], f"case {case.id}"
    if case.sheet not in cells.sheets:
        problems.append(f"{label}: sheet {case.sheet!r} does not exist")
    numbers = [step.n for step in case.steps]
    if numbers != sorted(set(numbers)):
        problems.append(f"{label}: step numbers must be unique and ascending, got {numbers}")
    for step in case.steps:
        where = f"{label} step {step.n}"
        if len(NUMBERED.findall(step.action)) > 1:
            problems.append(f"{where}: action holds {len(NUMBERED.findall(step.action))} numbered lines. Submit one step per numbered line, each with its own n")
        elif SENTENCES.search(step.action):
            problems.append(f"{where}: action describes more than one operation. Write one step per operation: open a screen, fill one field, press one button")
        if SENTENCES.search(step.expected):
            problems.append(f"{where}: expected holds more than one statement. Write one check step per statement (\"Xác nhận: A = B\"), all quoting the same cell")
        _check_source(problems, f"{where} action_source", step.action_source, cells)
        if step.expected and not step.expected_source:
            problems.append(f"{where}: expected needs expected_source (the cell and the words it comes from)")
        elif step.expected_source:
            _check_source(problems, f"{where} expected_source", step.expected_source, cells)
    for question in case.questions:
        _check_source(problems, f"{label} question", question, cells)
    if case.verdict == "ready" and not any(step.expected for step in case.steps):
        problems.append(f"{label}: ready needs at least one step with an expected result")
    if case.verdict == "ready" and case.questions:
        problems.append(f"{label}: unresolved questions require needs_info")
    if case.verdict == "ready":
        for key in ("action_source", "expected_source"):
            sources = [getattr(s, key) for s in case.steps if getattr(s, key)]
            problems.extend(f"{label} {key}: {issue}" for issue in cells.missing_lines(sources))
    if case.verdict == "needs_info" and not case.questions:
        problems.append(f"{label}: needs_info needs at least one question")
    if case.verdict == "skip" and not case.skip_reason:
        problems.append(f"{label}: skip needs skip_reason")
    return problems
