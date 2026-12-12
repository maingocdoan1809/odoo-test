"""Read the files produced for a dashboard case without rerunning retrieval."""
import re

from .. import OqaError, store
from ..run.context import case_dir, session_dir

KNOWLEDGE_HEADINGS = {
    "Known about this project (topic-matched)",
    "Verified patterns from earlier PASS cases on this screen",
    "Learned earlier in this session",
    "Additional Knowledge & Patterns (auto-added after stall)",
    "Operator hints for this testcase",
}


def _read(path, root):
    if not path.resolve().is_relative_to(root):
        return None
    try:
        with path.open(encoding="utf-8-sig", errors="replace") as stream:
            return {"text": stream.read(), "updated": path.stat().st_mtime}
    except (FileNotFoundError, PermissionError, IsADirectoryError):
        return None


def _knowledge(text, turn=None, opened=None):
    sections = re.split(r"(?m)^## (.+)\n", text)
    return [{"heading": heading, "text": body.strip(), "turn": turn, "opened": opened}
            for heading, body in zip(sections[1::2], sections[2::2])
            if heading in KNOWLEDGE_HEADINGS and body.strip()]


def read_case(sid, cid):
    case = store.case(sid, cid)
    if not case:
        raise OqaError("Không tìm thấy testcase.")
    root = (session_dir(sid) / "cases").resolve()
    folder = case_dir(sid, cid).resolve()
    if not folder.is_relative_to(root):
        raise OqaError("Đường dẫn testcase không hợp lệ.")
    attempt = case["attempts"] or 0
    run = folder / f"retry{attempt}" if attempt > 1 else folder
    brief = _read(folder / "brief.md", folder) or _read(folder / "context.md", folder)
    script = _read(run / "script.py", folder)
    turns = []
    mail = folder / "mail"
    for path in sorted(mail.glob("turn-*.md")):
        match = re.fullmatch(r"turn-(\d+)\.md", path.name)
        saved = _read(path, folder) if match else None
        if saved:
            number = match[1]
            opened = (mail / f"read-{number}.flag").is_file() or (mail / f"answer-{number}.txt").is_file()
            turns.append((int(number), opened, saved["text"]))
    if turns:
        knowledge = [entry for number, opened, text in turns for entry in _knowledge(text, number, opened)]
    else:
        knowledge = _knowledge(brief["text"]) if brief else []
    return {"attempt": attempt, "brief": brief, "script": script, "knowledge": knowledge}
