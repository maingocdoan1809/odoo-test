"""Where oqa keeps every file (`~/.odoo-test`), and the JSON and console helpers that go with it.

Never under AppData: Store Python on Windows virtualizes that folder and other programs cannot see it.
"""
import json
import os
import re
import sys
import time
from pathlib import Path
from uuid import uuid4

from .errors import MISSING, OqaError

NAME = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]*\Z")


def root() -> Path:
    """The data folder. `ODOO_TEST_HOME` overrides the default. Not created here."""
    return Path(os.environ.get("ODOO_TEST_HOME") or Path.home() / ".odoo-test")


def require() -> Path:
    """The data folder, which must already exist (made by `oqa init`)."""
    path = root()
    if not (path / "config.json").is_file():
        raise OqaError(f"{path} is not initialised. Run: oqa init", MISSING)
    return path


def venv_python() -> Path:
    return root() / "venv" / ("Scripts/python.exe" if os.name == "nt" else "bin/python")


def valid_name(name) -> str:
    if not isinstance(name, str) or not NAME.match(name):
        raise OqaError(f"Name {name!r} may only use letters, digits, '.', '_' and '-', and must start with a letter or digit.")
    return name


def workspace_dir(name) -> Path:
    return require() / "workspaces" / valid_name(name)


def new_id(prefix="") -> str:
    return f"{prefix}{time.strftime('%Y%m%d-%H%M%S')}-{uuid4().hex[:4]}"


def read_json(path, default=None):
    try:
        return json.loads(Path(path).read_text(encoding="utf-8-sig"))
    except (FileNotFoundError, ValueError):
        return default


def write_json(path, data, private=False):
    """Atomic write: UTF-8 without BOM, LF. `private` sets mode 600 where the OS supports it."""
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8", newline="\n")
    if private:
        try:
            tmp.chmod(0o600)
        except OSError:
            pass
    os.replace(tmp, path)


def utf8_console():
    os.environ.setdefault("PYTHONUTF8", "1")
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(encoding="utf-8", errors="replace")
        except (AttributeError, ValueError):
            pass


class Journal:
    def __init__(self, path):
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.seq = len(self.events())

    def events(self):
        if not self.path.is_file():
            return []
        rows = []
        for line in self.path.read_text(encoding="utf-8").splitlines():
            try:
                rows.append(json.loads(line))
            except ValueError:
                break
        return rows

    def add(self, event, **details):
        self.seq += 1
        row = {"seq": self.seq, "at": time.strftime("%Y-%m-%d %H:%M:%S"), "event": event, **details}
        with self.path.open("a", encoding="utf-8", newline="\n") as stream:
            stream.write(json.dumps(row, ensure_ascii=False) + "\n")
            stream.flush()
            os.fsync(stream.fileno())
        return row
