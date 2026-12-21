"""One module per command group. Each has `add_parser(sub)`; the parser sets `run` to its handler."""
from . import analyze, init, start, workspace

COMMANDS = [init, workspace, analyze, start]
