"""How a command prints: text for people, one JSON document with `--json`."""
import json
import sys


def emit(args, data, lines):
    """Print `lines` (list of str) or, with `--json`, `data`."""
    if getattr(args, "json", False):
        print(json.dumps(data, ensure_ascii=False, indent=2))
    else:
        print("\n".join(lines))


def status_line(ok, what, detail=""):
    return f"{'OK  ' if ok else 'FAIL'}  {what:<10} {detail}".rstrip()


def warn(message):
    print(message, file=sys.stderr)
