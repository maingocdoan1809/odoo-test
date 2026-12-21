"""oqa dashboard: the live command view of a session or an exploration browser, in a browser tab."""
import sys

from .. import session
from ..browser import client
from ..dashboard.live import LivePage
from ..dashboard.server import serve
from ..errors import OqaError


def add_parser(sub):
    parser = sub.add_parser("dashboard", help="open the live view of commands, inputs and outputs")
    target = parser.add_mutually_exclusive_group(required=True)
    target.add_argument("--session", help="a test session")
    target.add_argument("--browser", help="an exploration browser opened with oqa browser open")
    parser.add_argument("--no-browser", action="store_true", help="print the URL only")
    parser.set_defaults(run=run)


def run(args):
    folder = session.find(args.session) if args.session else client.directory(args.browser)
    if not folder.is_dir():
        raise OqaError(f"Nothing to show: {folder} does not exist.")
    serve(lambda token: LivePage(token, folder), open_browser=not args.no_browser,
          announce=lambda url: print(f"Live view: {url}  (Ctrl+C to close)", file=sys.stderr, flush=True), idle_seconds=None)
