"""result.json and the pictures of a session -> report.xlsx: a summary sheet, then one sheet per case."""
from pathlib import Path

from .. import home

FILLS = {"PASS": "C6EFCE", "FAIL": "FFC7CE", "BLOCKED": "FFEB9C", "PAUSED": "E4D9F7", "STOPPED": "D9D9D9", "DONE": "DDEBF7", "NOT_RUN": "EEEEEE"}
HEADERS = ("Step", "Action", "Expected", "Actual", "Status", "Screenshot")
WIDTHS = (7, 44, 36, 36, 11, 52)


def sheet_name(case_id, used):
    base = "".join("_" if c in '[]:*?/\\' else c for c in case_id)[:28] or "case"
    name, n = base, 2
    while name in used:
        name, n = f"{base[:25]}_{n}", n + 1
    used.add(name)
    return name


def picture(path: Path, width=360):
    from openpyxl.drawing.image import Image

    image = Image(str(path))
    image.height, image.width = image.height * width / image.width, width
    return image


def write(folder: Path) -> Path:
    from openpyxl import Workbook
    from openpyxl.styles import Alignment, Font, PatternFill

    result = home.read_json(folder / "result.json")
    if not result:
        raise FileNotFoundError("This session has no result.json yet: run it first.")
    book, used = Workbook(), set()
    summary = book.active
    summary.title = "Summary"
    summary.append(["Case", "Title", "Status", "Reason"])
    for case in result["cases"]:
        summary.append([case["id"], case["title"], case["status"], case["reason"]])
        summary.cell(summary.max_row, 3).fill = PatternFill("solid", fgColor=FILLS.get(case["status"], "FFFFFF"))
    for cell in summary[1]:
        cell.font = Font(bold=True)
    for column, width in zip("ABCD", (18, 44, 12, 70)):
        summary.column_dimensions[column].width = width
    for case in result["cases"]:
        sheet = book.create_sheet(sheet_name(case["id"], used))
        sheet.append([case["id"], case["title"], case["status"], case["reason"]])
        sheet.append(list(HEADERS))
        for cell in sheet[2]:
            cell.font = Font(bold=True)
        for column, width in zip("ABCDEF", WIDTHS):
            sheet.column_dimensions[column].width = width
        for step in case["steps"]:
            sheet.append([step["n"], step["action"], step["expected"], step["actual"], step["status"], ""])
            row = sheet.max_row
            sheet.cell(row, 5).fill = PatternFill("solid", fgColor=FILLS.get(step["status"], "FFFFFF"))
            for column in range(1, 5):
                sheet.cell(row, column).alignment = Alignment(wrap_text=True, vertical="top")
            shots = [folder / p for p in step["shots"] if p and (folder / p).is_file()]
            if shots:
                sheet.add_image(picture(shots[-1]), f"F{row}")
                sheet.row_dimensions[row].height = max(60, picture(shots[-1]).height * 0.75)
            else:
                sheet.cell(row, 6).value = "no picture"
    target = folder / "report.xlsx"
    book.save(target)
    return target
