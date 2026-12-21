"""One module per command group. Each has `add_parser(sub)`; the parser sets `run` to its handler."""
from . import init, workspace

COMMANDS = [init, workspace]
