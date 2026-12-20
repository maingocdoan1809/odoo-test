"""Thin client. Only the daemon imports Playwright."""
import http.client
import json
import os
from pathlib import Path
import subprocess
import sys
import time

from .platform import directory, mutex


def error(code, detail):
    return dict(ok=False, exit_code=2, code=code, error_class="TOOL", message=detail)


def send(meta, request, timeout):
    connection = http.client.HTTPConnection("127.0.0.1", meta["port"], timeout=timeout)
    try:
        connection.request("POST", "/exec", json.dumps(request).encode(),
                           {"X-OQA-Token": meta["token"], "Content-Type": "application/json"})
        response = connection.getresponse()
        if response.status != 200:
            raise ConnectionError("Daemon rejected request")
        return json.loads(response.read())
    finally:
        connection.close()


def discover():
    try:
        meta = json.loads((directory() / "server.json").read_text("utf8"))
        if send(meta, {"command": "ping"}, 1).get("pid") == meta["pid"]:
            return meta
    except (OSError, http.client.HTTPException, ValueError, KeyError):
        pass


def start():
    with mutex("start"):
        meta = discover()
        if meta:
            return meta
        env = os.environ.copy()
        env["PYTHONPATH"] = os.pathsep.join([str(Path(__file__).resolve().parents[2]), env.get("PYTHONPATH", "")])
        flags = subprocess.CREATE_NO_WINDOW | subprocess.CREATE_NEW_PROCESS_GROUP if os.name == "nt" else 0
        child = subprocess.Popen([sys.executable, "-m", "oqa.daemon"], env=env,
                                 stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                                 stderr=subprocess.DEVNULL, creationflags=flags, start_new_session=os.name != "nt")
        for _ in range(150):
            meta = discover()
            if meta:
                return meta
            if child.poll() is not None:
                break
            time.sleep(.08)
        raise OSError("OQA daemon startup failed")


def execute(request):
    from ..cli_commands import write_command
    if isinstance(request, dict) and isinstance(request.get("command"), str) and isinstance(request.get("args", {}), dict):
        if write_command(request["command"], request.get("args", {})):
            request = dict(request, write=True)
    try:
        timeout = float(request.get("timeout_s", 30))
        if not 0 < timeout <= 600:
            raise ValueError("Invalid timeout")
        meta = discover() or start()
    except (OSError, ValueError, TypeError) as exc:
        return error("DAEMON_UNAVAILABLE", str(exc))
    try:
        return send(meta, request, timeout + 2)
    except (OSError, ValueError, http.client.HTTPException) as exc:
        return error("WRITE_OUTCOME_UNKNOWN" if request.get("write") else "DAEMON_DISCONNECTED", str(exc))
