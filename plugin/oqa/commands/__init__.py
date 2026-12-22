"""One module per command group. Each has `add_parser(sub)`; the parser sets `run` to its handler.

Modules load on demand: `oqa init` runs on a bare Python that has none of the packages the other commands need, and loading every
command takes most of the start-up time of a call such as `oqa browser do`.
"""
from importlib import import_module

NAMES = ["init", "workspace", "sitemap", "survey", "analysis.bd", "analysis.analyze", "start", "form",
         "browser", "run", "report", "dashboard"]
# commands whose module has another name
MODULES = {"bd": "analysis.bd", "analyze": "analysis.analyze", "recipe": "start", "session": "report"}


def load(first=None):
    """The command modules to register: the one of the command asked for, or all when `first` is an option, unknown or missing."""
    name = MODULES.get(first, first)
    return [import_module(f"{__name__}.{n}") for n in ([name] if name in NAMES else NAMES)]
