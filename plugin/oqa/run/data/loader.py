"""Loads and removes the data of cases through one `odoo shell` that stays open during the run.

Only for an Odoo on this computer: its shell may create every record, which no login can do through the web (some models are read-only for all).
"""
import json
import os
import re
import secrets
import socket
import subprocess
import threading
import time
from pathlib import Path
from urllib.parse import urlsplit

from ... import home, workspace
from ...errors import OqaError
from . import lock

WORKER = Path(__file__).with_name("worker.py")
START_SECONDS = 180
ANSWER_SECONDS = 900
LOCAL = ("localhost", "127.0.0.1", "::1")
HOW = "Register it: oqa workspace shell NAME --python PYTHON --odoo-bin ODOO_BIN --conf ODOO_CONF"


def scope_name(sid, name) -> str:
    """The first part of the external ids: the session and what the data belongs to."""
    return re.sub(r"[^A-Za-z0-9]", "", sid) + "_" + re.sub(r"[^A-Za-z0-9]", "", name)


def changed_file(url, db, scope):
    return home.require() / "data" / lock.key(url, db) / f"{scope}.json"


class Loader:
    """`keep`: scopes an earlier run left on purpose, for a screen the AI still works on."""

    def __init__(self, ws, env="main", profile="admin", keep=()):
        config = workspace.load(ws)
        self.account, self.keep = (ws, env, profile), set(keep)
        self.shell = shell if (shell := config.get("odoo_shell") or {}).get("python") else {}
        target = workspace.env(config, env)
        self.url, self.db, self.login = target["url"], target["db"], config["profiles"][profile]["login"]
        self.process = self.stream = None
        self.about, self.guard = {}, threading.Lock()

    # The shell

    def command(self):
        if urlsplit(self.url).hostname not in LOCAL:
            raise OqaError(f"This case needs data loaded through the Odoo shell, which works only for an Odoo on this computer, not for {self.url}")
        if not self.shell:
            raise OqaError(f"This case needs data, and the workspace does not know the Odoo shell. {HOW}")
        return [self.shell["python"], self.shell["odoo_bin"], "shell", "-c", self.shell["conf"], "-d", self.db, "--no-http"]

    def open(self):
        """Start the shell once. Raises OqaError with the reason when it cannot serve this workspace."""
        if self.stream:
            return self
        command, token = self.command(), secrets.token_hex(16)
        folder = home.require() / "data" / lock.key(self.url, self.db)
        folder.mkdir(parents=True, exist_ok=True)
        env = {k: v for k, v in os.environ.items() if k not in ("PYTHONPATH", "PYTHONSAFEPATH", "PYTHONSTARTUP")}
        if self.shell.get("pythonpath"):
            env["PYTHONPATH"] = self.shell["pythonpath"]
        with socket.create_server(("127.0.0.1", 0)) as server, (folder / "shell.log").open("w", encoding="utf-8") as log:
            server.settimeout(1)
            code = (WORKER.read_text(encoding="utf-8") + f"\nserve(env, {self.login!r}, {server.getsockname()[1]}, {token!r})\n")
            try:
                self.process = subprocess.Popen(command, stdin=subprocess.PIPE, stdout=log, stderr=log, env=env, text=True, encoding="utf-8",
                                                start_new_session=os.name != "nt")             # a Ctrl+C is for oqa, which then closes the shell
                self.process.stdin.write(code)
                self.process.stdin.close()
            except OSError as error:
                raise OqaError(f"The Odoo shell did not start: {error}. {HOW}") from error
            self.stream = self._accept(server, token, folder / "shell.log")
        self.about = self._read()
        self._same_database()
        self.recover()
        return self

    def _accept(self, server, token, log):
        end = time.monotonic() + START_SECONDS
        while time.monotonic() < end:
            try:
                link, _ = server.accept()
            except TimeoutError:
                if self.process.poll() is not None:
                    tail = log.read_text(encoding="utf-8", errors="replace").strip().splitlines()[-3:]
                    raise OqaError("The Odoo shell ended: " + " | ".join(tail)) from None
                continue
            link.settimeout(ANSWER_SECONDS)
            stream = link.makefile("rw", encoding="utf-8", newline="\n")
            if stream.readline().strip() == token:
                return stream
            link.close()
        self.process.kill()
        raise OqaError(f"The Odoo shell did not answer in {START_SECONDS} seconds. See {log}")

    def _same_database(self):
        """The shell and the tested address must be the same database: a wrong --conf would write test data somewhere else."""
        try:
            tested = workspace.database_uuid(*self.account)
        except OqaError:                                                 # an account that may not read it: the names are the same at least
            return
        if tested and tested != self.about["uuid"]:
            self.close()
            raise OqaError(f"The Odoo shell opened another database {self.db} than the one at {self.url}. Check the --conf of the shell")

    def _read(self):
        line = self.stream.readline()
        if not line:
            self.stream = None
            raise OqaError("The Odoo shell ended while it was loading data")
        reply = json.loads(line)
        if "error" in reply:
            raise OqaError(reply["error"])
        return reply["ok"]

    def ask(self, what, **details):
        with self.guard:
            self.open()
            try:
                self.stream.write(json.dumps({"do": what, **details}, ensure_ascii=False) + "\n")
                self.stream.flush()
                return self._read()
            except OSError as error:
                self.stream = None
                raise OqaError(f"The Odoo shell does not answer: {error}") from error

    # Data

    def load(self, scope, data):
        """Put `data` in the database under `scope`, all of it or nothing."""
        path = changed_file(self.url, self.db, scope)
        if data.get("change"):
            self.unload(scope)
            home.write_json(path, self.ask("peek", change=data["change"]))
        return self.ask("load", scope=scope, data=data)

    def unload(self, scope) -> list[str]:
        """Take it back. Returns the records Odoo refused to delete."""
        path = changed_file(self.url, self.db, scope)
        left = self.ask("clean", scope=scope, changed=home.read_json(path, []))["left"]
        path.unlink(missing_ok=True)
        return left

    def has(self, scope) -> bool:
        return self.ask("has", scope=scope)

    def sweep(self) -> dict:
        return self.ask("sweep", keep=sorted(self.keep))

    def recover(self):
        """Values that a run changed and never put back, because the computer or the shell stopped."""
        for path in sorted(changed_file(self.url, self.db, "x").parent.glob("*.json")):
            if path.stem in self.keep:
                continue
            if (rows := home.read_json(path)) is not None:
                self.stream.write(json.dumps({"do": "restore", "rows": rows}, ensure_ascii=False) + "\n")
                self.stream.flush()
                self._read()
            path.unlink(missing_ok=True)

    def close(self, keep=False):
        """End the shell. `keep`: the data stays, because the AI still works on a screen that shows it."""
        if self.stream:
            try:
                if keep:
                    self.ask("bye")
                self.stream.close()
            except (OSError, OqaError):
                pass
            self.stream = None
        if self.process:
            try:
                self.process.wait(60)
            except subprocess.TimeoutExpired:
                self.process.kill()
