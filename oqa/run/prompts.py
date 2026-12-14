"""The reference texts of the CLI that coordinates a run: the script API and the analysis prompt."""
from pathlib import Path

PROMPTS = Path(__file__).resolve().parent.parent / "prompts"


def _read(name):
    return (PROMPTS / name).read_text(encoding="utf-8")


def api():
    return _read("api.md")
