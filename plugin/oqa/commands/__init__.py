"""One module per command group. Each has `add_parser(sub)`; the parser sets `run` to its handler.

Modules load on demand: `oqa init` runs on a bare Python that has none of the packages the other commands need.
"""
from importlib import import_module

NAMES = ["init", "workspace", "sitemap", "survey", "analysis.bd", "analysis.analyze", "start", "form",
         "browser", "run", "report", "dashboard"]


def load(first=None):
    """The command modules to register: only `init` when it is the command asked for, else all."""
    return [import_module(f"{__name__}.{name}") for name in (["init"] if first == "init" else NAMES)]
