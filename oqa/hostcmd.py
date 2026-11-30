"""How an agent is told to run oqa: the exact interpreter and entry file of this installation, and the session flags every command needs."""
import sys
from pathlib import Path

ENTRY = Path(__file__).resolve().parent.parent / "oqa.py"


def oqa():
    return f'"{sys.executable}" "{ENTRY}"'


def preamble(session):
    return (f"In this message oqa means: {oqa()} (use exactly this, from any folder). "
            f"Add --ws {session.ws} --session {session.id} to every oqa command.")
