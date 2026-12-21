"""Build and query the workspace's Basic Design pages."""
import sys
from pathlib import Path

from ... import workspace
from ...errors import OqaError
from ...testcase import bd_store, reader
from ..output import emit


def add_parser(sub):
    group = sub.add_parser("bd", help="read and search Basic Design workbooks").add_subparsers(dest="action", required=True)
    for name in ("status", "read", "submit", "skip", "search", "show"):
        parser = group.add_parser(name)
        parser.add_argument("--ws", required=True)
        parser.set_defaults(run=run)
        if name in ("read", "submit"):
            parser.add_argument("file")
        if name in ("read", "skip"):
            parser.add_argument("--sheet", required=name == "skip")
        if name == "submit":
            parser.add_argument("--key")
        if name == "skip":
            parser.add_argument("key")
            parser.add_argument("--reason", required=True)
        if name == "search":
            parser.add_argument("words", nargs="*")
            parser.add_argument("--model")
            parser.add_argument("--action", dest="xmlid")
            parser.add_argument("--limit", type=int, default=10)
        if name == "show":
            parser.add_argument("page")


def run(args):
    ws = args.ws
    workspace.load(ws)
    try:
        _run(args, ws)
    except (OSError, UnicodeError) as error:
        raise OqaError(f"Cannot read or store Basic Design: {error}") from error


def _run(args, ws):
    if args.action == "status":
        rows = bd_store.status(ws)
        lines = []
        for r in rows:
            lines.append(f"{r['state']}  {r['path']}  ({r['pages']} pages)  {r['key']}"
                         + (f"  pending: {', '.join(r['pending'])}" if r["pending"] else ""))
            lines.extend(f"    skipped {sheet}: {why}" for sheet, why in r["skipped"].items())
        emit(args, rows, lines or [f"No Excel files. Register a file or directory: oqa workspace bd add {ws} PATH"])
    elif args.action == "read":
        data = bd_store.read(ws, args.file)
        book = data["book"]
        if args.sheet:
            book["sheets"] = [s for s in book["sheets"] if s["name"] == args.sheet]
            if not book["sheets"]:
                raise OqaError(f"Unknown sheet {args.sheet!r}")
        lines = [f"key: {data['key']}", "format: oqa.bd/1", f"source: {data['source']}", f"sha256: {book['sha256']}"]
        emit(args, data, lines + reader.render(book))
    elif args.action == "submit":
        text = sys.stdin.read() if args.file == "-" else Path(args.file).read_text(encoding="utf-8-sig")
        entry = bd_store.submit(ws, text, args.key)
        emit(args, entry, [f"Stored {entry['screen']}  {entry['path']}"])
    elif args.action == "skip":
        bd_store.skip(ws, args.key, args.sheet, args.reason)
        emit(args, {"sheet": args.sheet, "reason": args.reason}, [f"Skipped {args.sheet}: {args.reason}"])
    elif args.action == "search":
        if args.limit < 1:
            raise OqaError("--limit must be positive")
        rows = bd_store.search(ws, args.words, args.model, args.limit, args.xmlid)
        lines = []
        for r in rows:
            lines.append(f"{r['screen']}  {r['model']}  {r['action']}  {r['source']} / {r['sheet']}  {r['path']}")
            lines.extend(f"    {line}" for line in r["matches"])
        emit(args, rows, lines or [f"No current pages matched. Check: oqa bd status --ws {ws}"])
    elif args.action == "show":
        data = bd_store.show(ws, args.page)
        emit(args, data, [data["text"], "== Original cells", *(f"{ref}  {text}" for ref, text in data["refs"].items())])
