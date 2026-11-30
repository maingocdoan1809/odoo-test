"""What each case needs before a worker is sent to it: a file the case works on, a second profile for a permission case. Read-only and advisory: the main
session reads the list, judges it and asks the user once for the whole run, instead of each worker finding the gap after minutes of work."""
import re

from . import refs, workspace
from .store import read_json

FILE_WORDS = re.compile(r"\b(?:csv|xlsx|xls|docx|pdf)\b|tệp\s+(?:nhập|dữ\s+liệu|thử\s+nghiệm|mẫu)|nhập\s+(?:danh\s+bạ|dữ\s+liệu)|tải\s+lên|\bimport", re.I)
SURE_FILE_WORDS = re.compile(r"\bcsv\b|tệp\s+(?:nhập|dữ\s+liệu|thử\s+nghiệm)|nhập\s+(?:danh\s+bạ|dữ\s+liệu)", re.I)
ROLE_WORDS = re.compile(r"phân\s+quyền|quyền\s+(?:sửa|xem|dùng|truy\s+cập)|không\s+có\s+quyền|chỉ\s+đọc|người\s+dùng\s+nội\s+bộ|vai\s+trò|\bpermission|\baccess\s+(?:right|denied)|\brole\b", re.I)


def _text(case):
    return " ".join(str(part) for part in (case.get("title"), case.get("pre"), *(case.get("steps") or []), case.get("expected"), case.get("note")) if part)


def check(session):
    """[{case, title, ready, needs: [{kind, sure, why, ask}]}] for every case of the session, in workbook order."""
    profiles = [account["name"] for account in workspace.load(session.ws).get("profiles", [])]
    registered = {item.get("case") for item in refs.items(session) if item.get("case")}
    analysis = {row["id"]: row for row in (read_json(session.dir / "analysis.json", {}) or {}).get("cases", [])}
    rows = []
    for case in session.cases()["cases"]:
        text = _text(case)
        needs = []
        if FILE_WORDS.search(text) and case["id"] not in registered and not case.get("refs") and not (analysis.get(case["id"]) or {}).get("refs"):
            needs.append({"kind": "file", "sure": bool(SURE_FILE_WORDS.search(text)),
                          "why": "the case works on a file and none is registered for it",
                          "ask": f"oqa ref add <path> --case {case['id']}"})
        if ROLE_WORDS.search(text) and len(profiles) < 2:
            needs.append({"kind": "role", "sure": False,
                          "why": f"the case is about who may do what, and the workspace has only the profile(s): {', '.join(profiles) or 'none'}",
                          "ask": "oqa init (add a second profile with its own login)"})
        rows.append({"case": case["id"], "title": case.get("title", ""), "ready": not needs, "needs": needs})
    return rows
