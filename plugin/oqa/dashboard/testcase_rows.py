"""The rows of the testcase workbook a case was read from, so a result can be compared with the file's own words."""
import re

from .. import home, session

REF = re.compile(r"^(?P<sheet>.+)!\$?[A-Z]+\$?(?P<first>\d+)(?::\$?[A-Z]+\$?(?P<last>\d+))?$")


def workbook(folder):
    """The stored copy of the analysed file."""
    meta = home.read_json(folder / "session.json") or {}
    return home.workspace_dir(meta["workspace"]) / "analyses" / home.valid_name(meta["analysis"]) / "source.xlsx"


def rows(folder, case_id) -> dict:
    """Every cell of the rows the steps of `case_id` quote, in file order."""
    _, _, analysis = session.load(folder.name)
    case = next(c for c in analysis["cases"] if c["id"] == case_id)
    wanted = {}
    for step in case["steps"]:
        for source in (step.get("action_source"), step.get("expected_source")):
            found = REF.match((source or {}).get("ref", ""))
            if found:
                wanted.setdefault(found["sheet"].strip("'"), set()).update(range(int(found["first"]), int(found["last"] or found["first"]) + 1))
    book = home.read_json(workbook(folder).with_name("cells.json")) or {}
    sheets = []
    for sheet in book.get("sheets", []):
        numbers = wanted.get(sheet["name"])
        if numbers:
            cells = [{"ref": c["ref"], "text": str(c["text"])} for c in sheet["cells"]
                     if int(re.search(r"\d+", c["ref"]).group()) in numbers]
            sheets.append({"sheet": sheet["name"], "cells": cells})
    return {"file": analysis["source"].get("file", ""), "sheets": sheets}
