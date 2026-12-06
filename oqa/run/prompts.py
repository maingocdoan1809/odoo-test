"""The texts sent to the case agent.

Stateless hosts (tests, a plain `ask`) get the whole prompt every time. A kept conversation (host.Conversation) gets the
brief once - write.md, API, context, the session protocol, the repair rules and the probe menu - and then only the new run
result, so a repair turn is a few thousand characters instead of a hundred thousand.
"""
from pathlib import Path

from .context import failure_text

PROMPTS = Path(__file__).resolve().parent.parent / "agents" / "prompts"


def _read(name):
    return (PROMPTS / name).read_text(encoding="utf-8")


def api():
    return _read("api.md")


def rules():
    """fix.md without its per-attempt placeholders."""
    return _read("fix.md").split("{api}", 1)[0].strip()


def write(context, previous=None, script_text=""):
    text = _read("write.md").replace("{api}", api()).replace("{context}", context)
    if previous and previous.get("verdict") == "BLOCKED":
        text += "\n## Previous blocked attempt\n" + failure_text(previous)
        if script_text:
            text += "\nPrevious script to repair:\n\n" + script_text
    return text


def brief(write_text, probe_menu):
    """The first message of a kept conversation."""
    return write_text + "\n\n" + _read("session.md").replace("{probe_menu}", probe_menu).replace("{rules}", rules())


def repair(*, stateful, context, code, failure, guidance="", observation="", recent=()):
    """The repair request: everything when stateless, only the new run result in a kept conversation."""
    parts = []
    if guidance:
        parts.append("## " + guidance)
    if observation:
        parts.append("## Current Playwright snapshot\n" + observation)
    if stateful:
        return "\n".join(["## Result of the last run", failure, *parts])
    text = (_read("fix.md").replace("{api}", api()).replace("{context}", context).replace("{script}", code)
            .replace("{failure}", failure))
    if parts:
        text += "\n" + "\n".join(parts)
    if recent:
        text += "\n## Recent failed attempts\n" + "\n".join(recent[-3:])
    return text
