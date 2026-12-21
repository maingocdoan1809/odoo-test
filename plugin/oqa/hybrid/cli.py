"""oqa hybrid check recipe.json; run with an independently approved digest."""
import argparse
import json
from pathlib import Path
from uuid import uuid4

from ..runtime.client import execute
from .service import digest, journal, report
from .journal import Blocked
from .runner import Runner


def control(recipe, approval, action, *, token=None, patch=None, regression=False, after=0, headed=False, single=False):
    if approval != digest(recipe):
        raise Blocked("Recipe has changed since approval")
    b = recipe["binding"]
    if action in ("events", "export", "stop"):
        with journal(b).locked() as log:
            state = next((e["state"] for e in reversed(log.events) if "state" in e and (not token or e["state"]["attempt"] == token["attempt"])), None)
            if not state or state["binding"] != b or (token and state["attempt"] != token["attempt"]):
                raise Blocked("No matching attempt")
            start = next(e["state"] for e in log.events if e["event"] == "start"
                         and e["state"]["attempt"] == state["attempt"])
            if any(start[k] != recipe[k] for k in ("commands", "expected", "binding")):
                raise Blocked("Different approved recipe")
            in_flight = state["status"] in {"INTENT", "SENT"}
            if action == "stop":
                state = Runner.stop_locked(log, token)
            result = report(state, log.events, after)
        if action == "stop" and not in_flight and not result["pending"]:
            execute(dict(session="hybrid-" + state["attempt"], command="close", args={}))
        return result
    attempt = uuid4().hex if action == "start" else token["attempt"]
    session = "hybrid-" + attempt
    if action in ("start", "resume"):
        opened = execute(dict(session=session, command="open", timeout_s=90,
                              args=dict(ws=b["ws"], env=b["env"], profile=b["profile"], headed=headed,
                                        oqa_session_id=b.get("sid"), case_id=b.get("case"))))
        if not opened["ok"]:
            raise Blocked(opened.get("message"))
    while True:
        args = dict(action=action, token=token, recipe=recipe, approval=approval, attempt=attempt,
                    patch=patch, regression=regression)
        reply = execute(dict(session=session, command="hybrid", args=args, timeout_s=120))
        if reply["ok"]:
            result = reply["data"]
        else:
            if action != "advance":
                raise Blocked(reply.get("message") or reply["code"])
            result = control(recipe, approval, "events", token=token, after=after)
            if result["status"] != "STOPPED" or any(
                result["token"][key] != token[key] for key in ("owner", "generation", "revision", "cursor")
            ):
                raise Blocked(reply.get("message") or reply["code"])
        if result["status"] in ("PASS", "FAIL", "STOPPED") and not result["pending"]:
            execute(dict(session=session, command="close", args={}))
        if single or result["status"] != "READY":
            return result
        action, token = "advance", result["token"]


def main(argv):
    parser = argparse.ArgumentParser(prog="oqa hybrid")
    parser.add_argument("action", choices=("check", "approve-studio", "start", "resume", "patch", "stop", "events", "export"))
    parser.add_argument("recipe", type=Path)
    parser.add_argument("--approval")
    parser.add_argument("--studio-root", type=Path)
    parser.add_argument("--token", type=json.loads)
    parser.add_argument("--patch", type=json.loads)
    parser.add_argument("--after", type=int, default=0)
    parser.add_argument("--regression", action="store_true")
    parser.add_argument("--headed", action="store_true")
    opts = vars(parser.parse_args(argv))
    try:
        recipe = json.loads(opts.pop("recipe").read_text(encoding="utf-8-sig"))
        if opts["action"] == "check":
            print(digest(recipe))
            return 0
        root = opts.pop("studio_root")
        if opts["action"] == "approve-studio":
            if root is None or not root.is_dir():
                raise ValueError("Provide the existing Studio artifact root")
            from oqa_studio.oqa_gateway import OqaGateway
            b = recipe["binding"]
            OqaGateway(root).approve_hybrid(b["sid"], b["case"], recipe, opts["approval"],
                                            regression=opts["regression"])
            print("Approved")
            return 0
        result = control(recipe, **opts)
        print(json.dumps(result, ensure_ascii=False))
        return {"PASS": 0, "FAIL": 1}.get(result["status"], 2)
    except (Blocked, OSError, TypeError, KeyError, ValueError, ImportError) as exc:
        print(json.dumps({"status": "BLOCKED", "reason": str(exc)}))
        return 2
