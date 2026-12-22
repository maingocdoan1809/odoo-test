"""Read every sheet of a workbook into cells with exact coordinates and merged blocks resolved.

The reader does not interpret anything. A merged block is one entry (`D5:D9`) that holds for every row it covers,
so the agent never reads an empty cell where the text really applies.
"""
import hashlib
from datetime import date, datetime
from pathlib import Path

from ..errors import OqaError

EXCEL = (".xlsx", ".xlsm")


def sha256(path) -> str:
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def _text(value):
    if isinstance(value, (datetime, date)):
        return value.isoformat(sep=" ") if isinstance(value, datetime) else value.isoformat()
    if isinstance(value, float) and value.is_integer():
        return str(int(value))
    return str(value).strip()


def read(path) -> dict:
    """{file, sha256, sheets: [{name, hidden, cells: [{ref, text, merged}]}]} in reading order (row by row)."""
    import openpyxl

    path = Path(path)
    if not path.is_file():
        raise OqaError(f"Workbook not found: {path}")
    if path.suffix.lower() not in EXCEL:
        raise OqaError(f"{path.name}: only .xlsx and .xlsm are supported. Save the file as .xlsx and try again.")
    try:
        book = openpyxl.load_workbook(path, data_only=True)
    except Exception as error:
        raise OqaError(f"Cannot open {path.name}: {error}") from error
    sheets = []
    for sheet in book.worksheets:
        anchors = {(r.min_row, r.min_col): r for r in sheet.merged_cells.ranges}
        covered = {(row, col) for r in sheet.merged_cells.ranges
                   for row in range(r.min_row, r.max_row + 1) for col in range(r.min_col, r.max_col + 1)}
        cells = []
        for row in sheet.iter_rows():
            for cell in row:
                key = (cell.row, cell.column)
                block = anchors.get(key)
                if key in covered and not block:
                    continue
                if cell.value is None or not _text(cell.value):
                    continue
                cells.append({"ref": block.coord if block else cell.coordinate,
                              "text": _text(cell.value), "merged": bool(block)})
        sheets.append({"name": sheet.title, "hidden": sheet.sheet_state != "visible", "cells": cells})
    return {"file": path.name, "sha256": sha256(path), "sheets": sheets}


def render(book) -> list[str]:
    """The lines an agent reads: `Sheet!REF text`, continuation lines indented, merged blocks marked."""
    lines = []
    for sheet in book["sheets"]:
        lines.append(f"== sheet {sheet['name']}" + (" (hidden)" if sheet["hidden"] else ""))
        for cell in sheet["cells"]:
            first, *rest = cell["text"].split("\n")
            lines.append(f"{sheet['name']}!{cell['ref']}{' [merged]' if cell['merged'] else ''}  {first}")
            lines.extend(f"    {line}" for line in rest)
    return lines
