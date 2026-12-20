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
    p = sub.add_parser("session", help="steps of the CLI that coordinates a run")
    s = p.add_subparsers(dest="se_cmd", required=True)
    q = s.add_parser("new")
    q.add_argument("--file", required=True)
    q.add_argument("--ws", required=True)
    q.add_argument("--cases")
    q.add_argument("--refs", nargs="*")
    q.add_argument("--files")
    q.add_argument("--profile", default="admin")
    for name in ("dump", "read-layout", "cases", "patch-cases", "drop-cases", "prompt", "import-cases", "import-analysis", "run", "reference", "wait", "ready", "watch", "digest", "summary", "approve-pass", "reject-pass", "requeue", "repair", "env-check", "env-gate", "triage", "sitemap", "pack", "judge", "calibrate"):
        q = s.add_parser(name)
        q.add_argument("--session", required=True)
        if name in ("import-cases", "import-analysis", "patch-cases", "read-layout"):
            q.add_argument("json", help="JSON file, or - for stdin")
        if name == "drop-cases":
            q.add_argument("--ids", required=True)
        if name in ("prompt", "import-analysis", "requeue", "run", "repair"):
            q.add_argument("--ids", help="comma-separated case ids (default: all selected)")
        if name in ("run", "ready", "repair"):
            q.add_argument("--scripts", help="folder with <case id>.py (default: the script stored on each case)")
        if name == "repair":
            q.add_argument("--run", action="store_true", help="rerun the cases whose script was edited since the failed attempt")
            q.add_argument("--giveup", action="store_true", help="stop repairing: keep the queued cases BLOCKED and let the session close")
        if name in ("run", "repair"):
            q.add_argument("--env", default="main")
            q.add_argument("--parallel", type=int, default=1, help="browsers at the same time")
            q.add_argument("--headed", action="store_true")
        if name in ("approve-pass", "reject-pass"):
            q.add_argument("--case", required=True)
            q.add_argument("--reason", required=name == "reject-pass", help="what the screenshots prove (approve) or what is wrong (reject)")
        if name == "reference":
            q.add_argument("--find", help="API keywords separated by |")
        if name == "requeue":
            q.add_argument("--user-said", help="the user's own words reopening a judged FAIL, BLOCKED or UNDETERMINED")
            q.add_argument("--keep-evidence", action="store_true", help="retain screenshots from previous attempts")
        if name == "wait":
            q.add_argument("--timeout", type=int, default=600)
        if name == "env-check":
            q.add_argument("--sync-lang", action="store_true", help="switch Odoo profile language to match the testcase UI language")
            q.add_argument("--lang", help="explicit Odoo lang code to switch to (e.g. en_US, ja_JP, vi_VN)")
            q.add_argument("--accept-lang", action="store_true", help="keep the profile's current Odoo language even if it differs from testcase text")
        if name == "env-gate":
            q.add_argument("--ids", help="comma-separated case ids (default: all selected)")
            q.add_argument("--waive", help="requirement id to lift (profile:NAME, pgadmin, clock); only on the user's word")
            q.add_argument("--user-said", help="the user's own words accepting the waiver (stored in the event)")
        if name == "triage":
            q.add_argument("--case", help="FAIL case to judge (omit to list the FAILs not judged yet)")
            q.add_argument("--class", dest="cls", choices=("product", "script", "env", "bd"), help="product defect, wrong script, environment, or BD unclear")
            q.add_argument("--note", help="what the screen showed, what the approved text says, why this class")
            q.add_argument("--bd-ref", help="for product: the BD sheet/row or testcase cell the expectation comes from")
        if name == "calibrate":
            q.add_argument("--count", type=int, default=0, help="controls to build from cases judged PASS (omit to see the measurement so far)")
        if name in ("pack", "judge"):
            q.add_argument("--case", help="case id" + (" (omit to list what waits for the judges)" if name == "judge" else ""))
            q.add_argument("--role", choices=("author", "verifier"), help="author: the agent that ran the case; verifier: another agent that sees the screen alone")
        if name == "judge":
            q.add_argument("--agent", help="name of the agent that answers; the verifier must be another one than the author")
            q.add_argument("--answers", help="JSON file with the answers (the ANSWER line of `session pack` shows the shape)")
        if name == "sitemap":
            q.add_argument("--screen", help="action XML ID (default: next unread screen)")
            q.add_argument("--part", type=int, help="1-based chunk index (default: next unread part)")
            q.add_argument("--max-chars", type=int, default=8000, help="max characters per chunk (default: 8000)")
        if name == "watch":
            q.add_argument("--after", type=int, default=-1, help="last event seen: the number printed by the previous call (default 0: everything so far)")
            q.add_argument("--timeout", type=int, default=900)
            q.add_argument("--follow", action="store_true", help="keep watching after the session is DONE or STOPPED: a dashboard click can restart it")
            q.add_argument("--stream", action="store_true", help="for the Monitor tool: print one line per event as it happens, never exit with --follow")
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
