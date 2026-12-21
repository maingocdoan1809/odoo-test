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
