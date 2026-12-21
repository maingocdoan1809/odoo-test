"""Command line entry: `oqa <command>`. Each command module adds its own parser and returns an exit code."""
import argparse
import sys

from . import __version__, home
from .commands import load
from .errors import OK, OqaError


def build_parser(first=None):
    parser = argparse.ArgumentParser(prog="oqa", description="Run Odoo UI testcases from Excel workbooks.")
    parser.add_argument("--version", action="version", version=f"oqa {__version__}")
    parser.add_argument("--json", action="store_true", help="print one JSON document instead of text")
    sub = parser.add_subparsers(dest="command", required=True)
    for module in load(first):
        module.add_parser(sub)
    return parser


def main(argv=None):
    home.utf8_console()
    argv = sys.argv[1:] if argv is None else argv
    args = build_parser(argv[0] if argv else None).parse_args(argv)
    try:
        return args.run(args) or OK
    except OqaError as error:
        print(f"oqa: {error}", file=sys.stderr)
        return error.code
