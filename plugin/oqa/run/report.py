"""The results and the pictures of a session -> report.xlsx: a summary sheet, then one sheet per case."""
import json
from pathlib import Path

from .. import home
from .session_run import whole_session

FILLS = {"PASS": "C6EFCE", "FAIL": "FFC7CE", "BLOCKED": "FFEB9C", "PAUSED": "E4D9F7", "STOPPED": "D9D9D9", "DONE": "DDEBF7", "NOT_RUN": "EEEEEE"}
HEADERS = ("Step", "Action", "Expected", "Actual", "Status", "Screenshot", "Checked by")
WIDTHS = (7, 44, 36, 36, 11, 52, 48)
MAX_TEXT = 32000                 # Excel refuses a longer cell
PICTURE = (360, 260)             # px
TALLEST = 540                    # px: Excel allows no taller row


def sheet_name(case_id, used):
    base = "".join("_" if c in '[]:*?/\\' else c for c in case_id)[:28] or "case"
    name, n = base, 2
    while name in used:
        name, n = f"{base[:25]}_{n}", n + 1
    used.add(name)
    return name


def cell_text(value):
    """What the screen showed, as one cell: a check on a list saw several rows."""
    from openpyxl.cell.cell import ILLEGAL_CHARACTERS_RE

    if value is None or isinstance(value, (int, float)):
        return value
    if isinstance(value, dict):
        value = [f"{k}: {v}" for k, v in value.items()]
    text = "\n".join(map(str, value)) if isinstance(value, (list, tuple)) else str(value)
    return ILLEGAL_CHARACTERS_RE.sub("", text)[:MAX_TEXT]


def checked_by(step):
    """The comparison behind the status of a step. A result nobody compared by command is the AI's reading of the picture."""
    who = {"tool": "Tool", "ai": "AI judged, review the picture"}.get(step.get("judged_by"), "")
    return "\n".join([who, *(f"{'ok' if c['ok'] else 'failed'}: {c['op']} {json.dumps(c['args'], ensure_ascii=False)}" for c in step.get("checks", []))]).strip()


def add_pictures(sheet, row, paths):
    """The pictures of a step under each other in its cell. Returns the height they take, in px."""
    from openpyxl.drawing.image import Image
    from openpyxl.drawing.spreadsheet_drawing import AnchorMarker, OneCellAnchor
    from openpyxl.drawing.xdr import XDRPositiveSize2D
    from openpyxl.utils.units import pixels_to_EMU as emu

    top, tallest = 0, min(PICTURE[1], TALLEST // len(paths) - 4)
    for path in paths:
        image = Image(str(path))
        scale = min(PICTURE[0] / image.width, tallest / image.height)
        width, height = round(image.width * scale), round(image.height * scale)
        image.anchor = OneCellAnchor(_from=AnchorMarker(col=5, row=row - 1, rowOff=emu(top)), ext=XDRPositiveSize2D(emu(width), emu(height)))
        sheet.add_image(image)
        top += height + 4
    return top


def cases_of(folder: Path):
    """What the session has now, also while it is running: result.json is only written when a run ends."""
    analysis = home.read_json(folder / "analysis.json")
    return whole_session(folder, analysis, {}) if analysis else (home.read_json(folder / "result.json") or {}).get("cases", [])


def write(folder: Path) -> Path:
    from openpyxl import Workbook
    from openpyxl.styles import Alignment, Font, PatternFill

    cases = cases_of(folder)
    if not cases:
        raise FileNotFoundError("No case of this session has a result yet: run it first.")
    book, used = Workbook(), set()
    summary = book.active
    summary.title = "Summary"
    summary.append(["Case", "Title", "Status", "Reason", "Judged by AI"])
    for case in cases:
        summary.append([case["id"], case["title"], case["status"], case["reason"],
                        ", ".join(f"step {n}" for n in case.get("ai_judged", []))])
        summary.cell(summary.max_row, 3).fill = PatternFill("solid", fgColor=FILLS.get(case["status"], "FFFFFF"))
    for cell in summary[1]:
        cell.font = Font(bold=True)
    for column, width in zip("ABCDE", (18, 44, 12, 70, 24)):
        summary.column_dimensions[column].width = width
    for case in cases:
        sheet = book.create_sheet(sheet_name(case["id"], used))
        sheet.append([case["id"], case["title"], case["status"], case["reason"]])
        sheet.append(list(HEADERS))
        for cell in sheet[2]:
            cell.font = Font(bold=True)
        for column, width in zip("ABCDEFG", WIDTHS):
            sheet.column_dimensions[column].width = width
        for step in case["steps"]:
            sheet.append([step["n"], step["action"], step["expected"], cell_text(step["actual"]), step["status"], "", checked_by(step)])
            row = sheet.max_row
            sheet.cell(row, 5).fill = PatternFill("solid", fgColor=FILLS.get(step["status"], "FFFFFF"))
            for column in (1, 2, 3, 4, 7):
                sheet.cell(row, column).alignment = Alignment(wrap_text=True, vertical="top")
            shots = [folder / p for p in step["shots"] if p and (folder / p).is_file()]
            if shots:
                sheet.row_dimensions[row].height = max(60, add_pictures(sheet, row, shots if len(shots) < 4 else [shots[0], *shots[-2:]]) * 0.75)
            else:
                sheet.cell(row, 6).value = "no picture"
    target = folder / "report.xlsx"
    book.save(target)
    return target
