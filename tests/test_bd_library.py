from collections import defaultdict
import json
import re

from oqa import OqaError, analyze, cli, paths, session_cmds, store, workspace
from oqa.bd.library import Library
from oqa.odoo import catalog
from oqa.run import context

TEAM = "sh.helpdesk.team"
ACTION = "helpdesk.team_action"
RULE = "Display Order must be greater than zero"


def make_library(root, records=None):
    root.mkdir()
    records = records or [
        {"doc": "D0036", "sheet": "D0036_02_チーム新規登録", "area": "row 587",
         "source": "file:///D:/BD/Team.xlsx", "text": f"AE587 {RULE} | AV587 ERR_093"},
        {"doc": "D0036", "sheet": "D0036_02_チーム新規登録", "area": "row 156",
         "source": "file:///D:/BD/Team.xlsx", "text": "Display Control is shown in debug mode only"},
        {"doc": "D0010", "sheet": "Issue Details", "area": "row 9",
         "source": "file:///D:/BD/Issue.xlsx", "text": "Issue Title is required before assigning an issue"},
    ]
    positions, terms, docs = [], defaultdict(list), defaultdict(list)
    with (root / "current.jsonl").open("wb") as stream:
        for i, record in enumerate(records):
            positions.append(stream.tell())
            stream.write((json.dumps(record, ensure_ascii=False) + "\n").encode())
            docs[record["doc"].lower()].append(i)
            for token in set(re.findall(r"[\w]{2,}", record["text"].lower())):
                terms[token].append(i)
    paths.write_json(root / "current.index.json", {"offsets": positions, "terms": terms, "docs": docs})
    paths.write_text(root / "history.jsonl", "Retired rule: Display Order can be zero")


def make_sitemap():
    actions = [
        {"xmlid": ACTION, "name": "Teams", "menu": "Team Management", "model": TEAM,
         "view_mode": "list,form", "bindings": {}, "menu_paths": ["Team Management"], "debug_menu_paths": []},
        {"xmlid": "helpdesk.issue_action", "name": "Issues", "menu": "Issue Management", "model": "x.issue",
         "view_mode": "list,form", "bindings": {}, "menu_paths": ["Issue Management"], "debug_menu_paths": []},
    ]
    paths.write_json(paths.ws_dir("demo") / "sitemap.admin.json", {
        "version": "19", "actions": actions,
        "catalog": {"schema": catalog.CATALOG_SCHEMA, "actions": actions, "menus": [], "views": []},
        "screens": {ACTION: {"xmlid": ACTION, "name": "Teams", "model": TEAM, "views": {}}}
    })


def test_closed_reply_query_prioritizes_the_subject_branch_and_cited_workbook(tmp_path):
    root = tmp_path / "BD"
    condition = "Trạng thái ticket A là hoàn thành; KH reply và subject không chứa subject lần trước"
    source = {"source": "file:///D:/BD/Ticket.xlsx", "area": "row 79"}
    make_library(root, [
        {**source, "doc": "D0007", "sheet": "Ticket Mail Layout", "text": "Reply button" * 8},
        {**source, "doc": "D0007", "sheet": "Ticket Logic", "text": f"I79 {condition}"},
        {**source, "doc": "D0007", "sheet": "Ticket Logic", "area": "row 79 part 2", "text": "L79 Tạo ticket mới B"},
        {**source, "doc": "CR0006", "sheet": "Batch", "text": "Run the Mail to Ticket batch."},
    ])
    lib = Library(root, {"d0007": "sh.helpdesk.ticket"})
    prompt = lib.context({"sh.helpdesk.ticket"}, "Tạo ticket khi reply lại ticket đã close", max_chars=950)
    assert prompt.index(condition) < prompt.index("Reply button")
    brief = lib.context({"sh.helpdesk.ticket"}, "Tạo ticket khi reply vào ticket Closed. D0007 Ticket Logic!I79:L79, CR0006.", max_chars=950)
    assert condition in brief and "L79 Tạo ticket mới B" in brief and "CR0006 | Batch" in brief
