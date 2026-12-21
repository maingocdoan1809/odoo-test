"""One module per command group. Each has `add_parser(sub)`; the parser sets `run` to its handler."""
from . import analyze, browser, dashboard, form, init, report, run, sitemap, start, workspace

COMMANDS = [init, workspace, sitemap, analyze, start, form, browser, run, report, dashboard]
