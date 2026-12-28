"""The results and the pictures of a session -> report.xlsx: a summary sheet, then one sheet per case."""
import json
from pathlib import Path

from .. import home
from . import prepared
from .session_run import whole_session

FILLS = {"PASS": "C6EFCE", "REVIEW": "F4B183", "FAIL": "FFC7CE", "BLOCKED": "FFEB9C", "PAUSED": "E4D9F7", "STOPPED": "D9D9D9", "DONE": "DDEBF7", "NOT_RUN": "EEEEEE",
         prepared.LOADED: "C6EFCE", prepared.NOT_LOADED: "FFEB9C", prepared.NOT_RECORDED: "EEEEEE"}
KINDS = {"none": "Must hold no record", "change": "Change", "records": "Use or create", "fill": "Create until the page is full"}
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


def checked_by(step, loose=""):
    """The comparison behind the status of a step. A result nobody compared by command is the AI's reading of the picture."""
    who = {"tool": "Tool", "ai": "AI judged, review the picture"}.get(step.get("judged_by"), "")
    return "\n".join([who, *([f"Looser than the testcase: {loose}"] if loose else []), *(f"{'ok' if c['ok'] else 'failed'}: {c['op']} {json.dumps(c['args'], ensure_ascii=False)}" for c in step.get("checks", []))]).strip()


def words(values) -> str:
    """Field values, one per line."""
    return "\n".join(f"{name}: {json.dumps(v, ensure_ascii=False) if isinstance(v, (dict, list)) else v}" for name, v in values.items())


def stored(record) -> str:
    before = record.get("before", {})
    values = {name: f"{before[name]} -> {v}" if name in before else v for name, v in record["values"].items()}
    return f"#{record['id']} {record['name']}\n{words(values)}"


def data_rows(log):
    """The rows of the test data above the steps: what happened to it, then one row for every kind of record."""
    if not log:
        return []
    done = f"Loaded {log['at']}" if log["at"] else log["reason"] or "This run kept no record of its data"
    back = f"Taken back {log['back']}" if log["back"] else "Still in the database when this report was made" if log["at"] else ""
    again = log.get("checked") or {}
    checked = f"Compared again after the case {again['at']}: {again['note']}" if again else ""
    asked = "Every field was compared with the script after loading" if log["at"] else ""
    changed = f"THE TEST DATA WAS CHANGED AFTER THIS CASE HAD FAILED ({log['changed_after_fail']}): review it" if log.get("changed_after_fail") else ""
    assumed = [f"Assumed by the AI, not in the testcase: {name} ({why})" for name, why in log.get("assumed", {}).items()]
    left = f"Not taken back: {', '.join(log['left'])}" if log["left"] else ""
    rows = [("Data", "Test data", "", done, log["status"], "\n".join(filter(None, [changed, *assumed, asked, checked, *again.get("changes", []), back, left])))]
    for item in log["items"]:
        count, shown = item["count"], item["stored"]
        asked = json.dumps(item["asked"][0], ensure_ascii=False) if item["kind"] == "none" else "\n\n".join(map(words, item["asked"]))
        found = f"{count or 0} existing records hidden until the case was over" if item["kind"] == "none" and log["at"] else "\n\n".join(map(stored, shown))
        more = f"First {len(shown)} of {count} records" if count and shown and count > len(shown) else ""
        hidden = f"The tested account sees {item['seen']} of them" if item.get("seen") is not None and count and item["seen"] < count else ""
        used = f"{item['reused']} existing used, {count - item['reused']} created" if item["kind"] == "records" and log["at"] and count is not None and "reused" in item else ""
        amount = f" {count}" if count and item["kind"] in ("records", "fill") else ""
        rows.append(("Data", f"{KINDS[item['kind']]}{amount}: {item['model']}", asked, found, "", "\n".join(filter(None, [used, more, hidden, "Read back from Odoo" if found else ""]))))
    return rows


def data_summary(log) -> str:
    made = [f"{i['count']} {i['model']}" + (" (changed)" if i["kind"] == "change" else "") for i in (log or {}).get("items", []) if i["count"] and i["kind"] != "none"]
    note = " - DATA CHANGED AFTER A FAIL" if (log or {}).get("changed_after_fail") else ""
    return ", ".join(made) + note + ("" if not made or log["status"] == prepared.LOADED else f" ({log['status']})")


def first_run(case) -> str:
    """What a case found before it ran again: whoever reads the result has to know."""
    first = case.get("first")
    if not first:
        return ""
    decided = first.get("decision")
    verdict = ("NOT ACCEPTED YET: it passed only after a failure, look before you count it" if first["needs_user"]
               else f"{'Accepted' if decided['accepted'] else 'Rejected'} by the user {decided['at']}" if decided else "")
    past = [f"{a['at']} {a['status']}: {a['reason']}" for a in first["attempts"]]
    script = ["The script was changed:", *first["changes"]] if first["changes"] else ["The script is the same."]
    return "\n".join(filter(None, [verdict, "Earlier attempts:", *past, *script]))


def pictures(step):
    """The pictures of a step the report shows: the first, the last two, and every one of a failed check."""
    shots = [p for p in step["shots"] if p]
    if len(shots) < 4:
        return shots
    keep = {shots[0], *shots[-2:], *step.get("failed_shots", [])}
    return [p for p in dict.fromkeys(shots) if p in keep]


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


def dress(sheet, row, status):
    from openpyxl.styles import Alignment, PatternFill

    sheet.cell(row, 5).fill = PatternFill("solid", fgColor=FILLS.get(status, "FFFFFF"))
    for column in (1, 2, 3, 4, 7):
        sheet.cell(row, column).alignment = Alignment(wrap_text=True, vertical="top")


def write(folder: Path) -> Path:
    from openpyxl import Workbook
    from openpyxl.styles import Font, PatternFill

    cases = cases_of(folder)
    if not cases:
        raise FileNotFoundError("No case of this session has a result yet: run it first.")
    recipes = {c["id"]: home.read_json(folder / "recipes" / f"{c['id']}.json") or {} for c in cases}
    logs = {c["id"]: prepared.of(folder, c["id"], recipes[c["id"]]) for c in cases}
    book, used = Workbook(), set()
    summary = book.active
    summary.title = "Summary"
    summary.append(["Case", "Title", "Status", "Reason", "Judged by AI", "Test data"])
    for case in cases:
        summary.append([case["id"], case["title"], case["status"], cell_text("\n".join(filter(None, [case["reason"], first_run(case)]))),
                        ", ".join(f"step {n}" for n in case.get("ai_judged", [])), data_summary(logs[case["id"]])])
        summary.cell(summary.max_row, 3).fill = PatternFill("solid", fgColor=FILLS.get(case["status"], "FFFFFF"))
    for cell in summary[1]:
        cell.font = Font(bold=True)
    for column, width in zip("ABCDEF", (18, 44, 12, 70, 24, 44)):
        summary.column_dimensions[column].width = width
    for case in cases:
        sheet = book.create_sheet(sheet_name(case["id"], used))
        sheet.append([case["id"], case["title"], case["status"], case["reason"]])
        sheet.append(list(HEADERS))
        for cell in sheet[2]:
            cell.font = Font(bold=True)
        for column, width in zip("ABCDEFG", WIDTHS):
            sheet.column_dimensions[column].width = width
        for number, action, asked, found, status, note in data_rows(logs[case["id"]]):
            sheet.append([number, action, cell_text(asked), cell_text(found), status, "", cell_text(note)])
            dress(sheet, sheet.max_row, status)
        for step in case["steps"]:
            sheet.append([step["n"], step["action"], step["expected"], cell_text(step["actual"]), step["status"], "", checked_by(step, recipes[case["id"]].get("loose", {}).get(str(step["n"]), ""))])
            row = sheet.max_row
            dress(sheet, row, step["status"])
            shots = [folder / p for p in pictures(step) if (folder / p).is_file()]
            if shots:
                for start in range(0, len(shots), 3):          # every failed check keeps its picture: the rest goes on the rows below
                    if start:
                        sheet.append([step["n"]])
                    height = add_pictures(sheet, sheet.max_row, shots[start:start + 3])
                    sheet.row_dimensions[sheet.max_row].height = max(60, height * 0.75)
            else:
                sheet.cell(row, 6).value = "no picture"
    target = folder / "report.xlsx"
    book.save(target)
    return target
