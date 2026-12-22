"""Start, find and talk to the browser daemon of a named session. No Playwright here: this runs in the CLI process."""
import http.client
import json
import time
from pathlib import Path

from .. import home
from . import process
from ..errors import MISSING, OqaError


def directory(name) -> Path:
    """Where a named browser keeps its files: inside the session for `run-<session>`, else `<home>/browsers/<name>`."""
    if name.startswith("run-s-"):
        from .. import session
        sid, _, slot = name[4:].partition(".")
        return session.browser_dir(session.find(sid), int(slot or 1))
    return home.require() / "browsers" / home.valid_name(name)


def running_in(folder) -> list[str]:
    """The browsers of a session that are open now."""
    from .. import session
    names = [session.browser_name(folder.name, slot) for slot in session.browser_slots(folder)]
    return [name for name in names if alive(meta(name))]


def meta(name):
    return home.read_json(directory(name) / "daemon.json")


def idle(info) -> bool:
    """The browser answers now: it is not in the middle of an operation."""
    try:
        return bool(info) and send(info, "ping", {}, 2).get("pid") == info["pid"]
    except (OSError, ValueError, http.client.HTTPException, OqaError):
        return False


def alive(info) -> bool:
    """The browser is open. It does one thing at a time, so one that accepts the connection and does not answer yet is busy, not closed."""
    try:
        return bool(info) and send(info, "ping", {}, 2).get("pid") == info["pid"]
    except TimeoutError:
        return True
    except (OSError, ValueError, http.client.HTTPException, OqaError):
        return False


def send(info, method, params, timeout):
    connection = http.client.HTTPConnection("127.0.0.1", info["port"], timeout=timeout)
    try:
        try:
            connection.connect()
        except TimeoutError as error:                               # nobody listens (Windows is slow to say so): not the same as a slow answer
            raise ConnectionRefusedError(f"port {info['port']} does not accept connections") from error
        connection.request("POST", "/call", json.dumps({"method": method, "params": params}).encode(),
                           {"X-OQA-Token": info["token"], "Content-Type": "application/json"})
        answer = json.loads(connection.getresponse().read())
    finally:
        connection.close()
    if not answer["ok"]:
        raise OqaError(answer["error"])
    return answer["result"]


def start(name, ws, env, profile, headed, out: Path | None = None) -> dict:
    """The daemon info of `name`: reuse a live one, or start it and wait until it has signed in."""
    info = meta(name)
    if alive(info):
        return info
    out = out or directory(name)
    out.mkdir(parents=True, exist_ok=True)
    for stale in ("daemon.json", "daemon-error.json"):
        (out / stale).unlink(missing_ok=True)
    child = process.spawn_detached("oqa.browser.daemon", "--name", name, "--ws", ws, "--env", env, "--profile", profile, "--out", str(out),
                                   *(["--headed"] if headed else []), log=(out / "daemon.log").open("ab"))
    deadline = time.time() + 90
    while time.time() < deadline:
        info = home.read_json(out / "daemon.json")
        if info and alive(info):
            return info
        failed = home.read_json(out / "daemon-error.json")
        if failed or child.poll() is not None:
            raise OqaError(f"The browser could not start: {(failed or {}).get('error') or 'see ' + str(out / 'daemon.log')}", MISSING)
        time.sleep(0.3)
    raise OqaError(f"The browser did not become ready in 90 s. See {out / 'daemon.log'}", MISSING)


def call(name, method, params=None, timeout=120):
    info = meta(name)
    if not alive(info):
        raise OqaError(f"No browser named {name!r} is running. Open one: oqa browser open --ws WORKSPACE --name {name}", MISSING)
    return send(info, method, params or {}, timeout)
