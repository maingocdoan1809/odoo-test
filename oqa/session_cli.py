"""CLI subparser registration and knowledge subcommands for `oqa session` and `oqa knowledge`."""
import json
import sys
from pathlib import Path

from . import OqaError, store


def _print(obj):
    print(json.dumps(obj, ensure_ascii=False, indent=1, default=str) if not isinstance(obj, str) else obj)


def _load_json(path):
    text = sys.stdin.read() if path == "-" else Path(path).read_text(encoding="utf-8-sig")
    try:
        return json.loads(text)
    except ValueError as e:
        raise OqaError(f"{path}: not valid JSON ({e})")


def _text(path):
    return sys.stdin.read() if path == "-" else Path(path).read_text(encoding="utf-8-sig")


def _ids(a):
    return set(a.ids.split(",")) if getattr(a, "ids", None) else None


def _knowledge_add(a):
    sess = store.session(a.session) if a.session else None
    kid = store.add_knowledge(a.ws or sess["ws"], a.text, model=a.model or "", screen=a.screen or "", kind=a.kind,
                              evidence=f"{a.session or ''} {a.evidence or ''}".strip(), status="draft")
    _print({"knowledge": kid, "status": "draft"})


def _knowledge_list(a):
    status = None if a.status == "all" else a.status
    rows = store.knowledge(a.ws, status)
    _print([{"id": r["id"], "status": r["status"], "model": r["model"], "screen": r["screen"], "text": r["text"]} for r in rows])


def _knowledge_approve(a):
    if a.all:
        drafts = store.knowledge(a.ws, "draft")
        for r in drafts:
            store.set_knowledge(r["id"], status="approved")
        _print({"approved": [r["id"] for r in drafts], "count": len(drafts)})
        return
    if not a.id:
        raise OqaError("Pass --id <knowledge_id> or --all.")
    store.set_knowledge(a.id, status="approved")
    _print({"approved": [a.id], "count": 1})


def cmd_knowledge(a):
    {"add": _knowledge_add, "list": _knowledge_list, "approve": _knowledge_approve}[a.kn_cmd](a)
    return 0


def register(sub, cmd_session):
    p = sub.add_parser("session", help="steps for a coordinating Claude session (no agent CLI is started)")
    s = p.add_subparsers(dest="se_cmd", required=True)
    q = s.add_parser("new")
    q.add_argument("--file", required=True)
    q.add_argument("--ws", required=True)
    q.add_argument("--cases")
    q.add_argument("--refs", nargs="*")
    q.add_argument("--files")
    q.add_argument("--profile", default="admin")
    q.add_argument("--workers", type=int, help="maximum cases run concurrently")
    q.add_argument("--case-timeout", type=int, help="seconds per case, including agent and replay")
    q.add_argument("--run-timeout", type=int, help="seconds for the approved run, including replay")
    for name in ("dump", "read-layout", "cases", "patch-cases", "drop-cases", "prompt", "import-cases", "import-analysis", "briefs", "run", "wait", "ready", "watch", "next", "claim", "reference", "reply", "ask", "answer", "digest", "summary", "advise", "review-packet", "hint", "approve-pass", "reject-pass", "requeue", "env-check"):
        q = s.add_parser(name)
        q.add_argument("--session", required=True)
        if name in ("import-cases", "import-analysis", "patch-cases", "read-layout"):
            q.add_argument("json", help="JSON file, or - for stdin")
        if name == "drop-cases":
            q.add_argument("--ids", required=True)
        if name in ("prompt", "import-analysis", "briefs", "requeue"):
            q.add_argument("--ids", help="comma-separated case ids (default: all selected)")
        if name == "briefs":
            q.add_argument("--env", default="main")
        if name == "run":
            q.add_argument("--workers", type=int)
        if name == "requeue":
            q.add_argument("--keep-evidence", action="store_true", help="retain screenshots from previous attempts")
        if name == "wait":
            q.add_argument("--timeout", type=int, default=600)
        if name == "watch":
            q.add_argument("--after", type=int, default=-1, help="last event seen: the number printed by the previous call (default 0: everything so far)")
            q.add_argument("--timeout", type=int, default=900)
            q.add_argument("--follow", action="store_true", help="keep watching after the session is DONE or STOPPED: a dashboard click can restart it")
            q.add_argument("--stream", action="store_true", help="for the Monitor tool: print one line per event as it happens, never exit with --follow")
        if name in ("next", "reply", "ask", "answer", "advise", "review-packet", "hint", "approve-pass", "reject-pass"):
            q.add_argument("--case", required=True)
        if name == "next":
            q.add_argument("--wait", type=int, default=120)
            q.add_argument("--part", type=int, default=1, help="page of a long message (the footer says when more follows)")
        if name == "reference":
            q.add_argument("--find", help="API keywords separated by |")
            q.add_argument("--part", type=int, default=1)
        if name == "claim":
            q.add_argument("--worker", required=True)
            q.add_argument("--wait", type=int, default=60)
        if name in ("claim", "next"):
            q.add_argument("--recover", action="store_true", help="include the case brief with an outstanding repair or verification turn")
        if name == "reply":
            q.add_argument("file", help="file with the reply, or - for stdin")
            q.add_argument("--wait", type=int, default=120, help="seconds to wait for the next message and print it (0: do not wait)")
        if name in ("next", "reply"):
            q.add_argument("--continue-as", help="claim the next case for this worker when the current case finishes")
        if name == "ask":
            q.add_argument("question")
            q.add_argument("--options", help="quick answers shown as buttons on the dashboard, separated by | (the user can still type another answer)")
            q.add_argument("--wait", type=int, default=540, help="seconds to wait for the user's answer on the dashboard before returning NO ANSWER YET")
        if name == "answer":
            q.add_argument("--wait", type=int, default=540)
        if name == "hint":
            q.add_argument("text")
        if name == "reject-pass":
            q.add_argument("--reason", required=True)
        if name == "approve-pass":
            q.add_argument("--reason", help="what the screenshots prove (kept in the event log)")
    p.set_defaults(fn=cmd_session)

    p = sub.add_parser("knowledge", help="notes learned about this Odoo")
    s = p.add_subparsers(dest="kn_cmd", required=True)
    q = s.add_parser("add", help="save a draft note; the owner approves it later")
    q.add_argument("text")
    q.add_argument("--session")
    q.add_argument("--ws")
    q.add_argument("--model")
    q.add_argument("--screen")
    q.add_argument("--kind", default="quirk")
    q.add_argument("--evidence")
    q = s.add_parser("list", help="list workspace knowledge (draft/approved/all)")
    q.add_argument("--ws", required=True)
    q.add_argument("--status", default="all", choices=("draft", "approved", "all"))
    q = s.add_parser("approve", help="approve one draft note (--id) or all drafts (--all)")
    q.add_argument("--ws", required=True)
    q.add_argument("--id")
    q.add_argument("--all", action="store_true")
    p.set_defaults(fn=cmd_knowledge)
