"""Run replay cases in a Playwright browser owned by this invocation."""
import json
import os
import queue
import subprocess
import threading
from contextlib import contextmanager
from contextvars import ContextVar
from pathlib import Path

from . import browser, connect, workspace
from .secrets import SecretStoreUnavailable, default_store
from .state import GateError


_active = ContextVar("replay_browser_pool", default=None)
_script = Path(__file__).with_name("web") / "replay_browser.cjs"


class BrowserPool:
    def __init__(self):
        self.process = None

    def execute(self, node, config):
        if self.process is None or self.process.poll() is not None:
            self.process = subprocess.Popen(
                [str(node), str(_script), "--batch"], stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                stderr=subprocess.DEVNULL, text=True, encoding="utf-8",
                creationflags=subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0,
            )
            self.responses = queue.Queue()
            threading.Thread(target=self._read, args=(self.process, self.responses), daemon=True).start()
        blocks = config["blocks"]
        actions = sum(len(block["code"]) for block in blocks)
        checks = sum(len(block["check"]) for block in blocks)
        viewing = (actions * config["action_delay_ms"] + len(blocks) * config["step_delay_ms"]) / 1000
        timeout = 60 + 60 * len(config["accounts"]) + (actions + checks) * (config["timeout"] / 1000 + 2) + viewing
        try:
            self.process.stdin.write(json.dumps(config) + "\n")
            self.process.stdin.flush()
            return self.responses.get(timeout=timeout)
        except (OSError, queue.Empty) as error:
            self.close()
            raise GateError("The replay browser stopped responding.") from error

    @staticmethod
    def _read(process, responses):
        for line in process.stdout:
            responses.put(line)
        responses.put("")

    def close(self):
        if self.process is None:
            return
        process, self.process = self.process, None
        try:
            process.stdin.close()
        except OSError:
            pass
        try:
            process.wait(timeout=10)
        except subprocess.TimeoutExpired:
            process.kill()
            process.wait()
        finally:
            process.stdout.close()


def pooled():
    return _active.get() is not None


@contextmanager
def batch(enabled):
    if not enabled or pooled():
        yield
        return
    pool = BrowserPool()
    token = _active.set(pool)
    try:
        yield
    finally:
        _active.reset(token)
        pool.close()


def run(session, ws, initial, blocks, timings, video_dir):
    from playwright._impl._driver import compute_driver_executable

    node, cli = compute_driver_executable()
    accounts = {}
    store = default_store()
    profiles = {account["name"]: account for account in ws["profiles"]}
    for name in {initial, *(block["profile"] for block in blocks if block.get("profile"))}:
        if name not in profiles:
            raise GateError(f"Unknown workspace profile {name}.")
        try:
            password = store.get(workspace.secret_ref(ws["name"], name, ws["env"]))
        except SecretStoreUnavailable:
            password = None
        accounts[name] = {"login": profiles[name]["login"], "password": password,
                          "state": connect.storage_path(session, name) if ws["env"] == workspace.MAIN_ENV else None}
    config = {"module": str(Path(cli).parent), "url": ws["url"], "db": ws["db"], "workspace": session.ws, "env": ws["env"],
              "initial": initial, "accounts": accounts, "blocks": blocks, **timings,
              "channel": browser.headless_channel(), "viewport": browser.VIEWPORT, "videoDir": str(video_dir) if video_dir else None}
    runner = _active.get()
    if runner:
        output = runner.execute(node, config)
    else:
        child = subprocess.run([str(node), str(_script)], input=json.dumps(config), capture_output=True,
                               text=True, encoding="utf-8", errors="replace",
                               creationflags=subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0)
        output = child.stdout
    try:
        result = json.loads(output)
    except ValueError as error:
        raise GateError("The replay browser closed without reporting a result.") from error
    if result.get("status") not in ("PASS", "FAIL", "CANCELLED", "BLOCKED"):
        raise GateError("The replay browser returned an invalid result.")
    return result
