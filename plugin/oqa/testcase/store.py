"""Where analyses live: `<home>/workspaces/<ws>/analyses/<id>/`."""
import shutil
from pathlib import Path

from .. import home, workspace
from ..errors import OqaError


def directory(ws, analysis_id) -> Path:
    workspace.load(ws)
    return home.workspace_dir(ws) / "analyses" / home.valid_name(analysis_id)


def create(ws, source, book) -> Path:
    """A new analysis folder with the workbook copy and its cells."""
    analysis_id = home.new_id("a-")
    folder = directory(ws, analysis_id)
    folder.mkdir(parents=True)
    shutil.copy2(source, folder / "source.xlsx")
    home.write_json(folder / "cells.json", book)
    return folder


def existing(ws, analysis_id) -> Path:
    folder = directory(ws, analysis_id)
    if not (folder / "cells.json").is_file():
        raise OqaError(f"Analysis {analysis_id} does not exist in {ws}. Run: oqa analyze read FILE --ws {ws}")
    return folder


def load(ws, analysis_id) -> dict:
    data = home.read_json(existing(ws, analysis_id) / "analysis.json")
    if not data:
        raise OqaError(f"Analysis {analysis_id} has no analysis.json yet. Submit it: oqa analyze submit FILE --ws {ws}")
    return data


def answers(ws, analysis_id) -> list[dict]:
    """The user's answers to the questions of an analysis: [{case, question, ref, answer, at}]."""
    return home.read_json(existing(ws, analysis_id) / "answers.json", []) or []


def save_answers(ws, analysis_id, given) -> list[dict]:
    """Keep the answers (a later answer to the same question replaces the earlier one). Returns all of them."""
    import time

    kept = {(a["case"], a.get("ref", ""), a["question"]): a for a in answers(ws, analysis_id)}
    for item in given:
        if not str(item.get("answer", "")).strip():
            continue
        kept[(item["case"], item.get("ref", ""), item["question"])] = {"case": item["case"], "question": item["question"], "ref": item.get("ref", ""),
                                                  "answer": str(item["answer"]).strip(), "at": time.time()}
    rows = sorted(kept.values(), key=lambda a: (a["case"], a["question"]))
    home.write_json(existing(ws, analysis_id) / "answers.json", rows)
    return rows


def skipped(ws, analysis_id) -> list[str]:
    """Case ids the user chose to leave out of the analysis."""
    return home.read_json(existing(ws, analysis_id) / "skipped.json", []) or []


def save_skipped(ws, analysis_id, case_ids) -> list[str]:
    rows = sorted(set(case_ids))
    home.write_json(existing(ws, analysis_id) / "skipped.json", rows)
    return rows
