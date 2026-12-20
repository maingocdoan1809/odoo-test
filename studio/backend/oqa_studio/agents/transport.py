from __future__ import annotations

import asyncio
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
import json
import os
from pathlib import Path
import re
import shutil
import subprocess

from oqa import paths


class AgentError(RuntimeError):
    def __init__(self, code: str, message: str):
        super().__init__(message)
        self.code = code


@dataclass(frozen=True)
class Profile:
    id: str
    provider: str
    executable: str | None = None
    config_scope: str | None = None
    model: str | None = None
    effort: str | None = None
    policy: str = "ask"

    @property
    def credential_scope(self) -> tuple[str, str]:
        var, default = HOMES[self.provider]
        if var is None:
            return self.provider, "os-user"
        return self.provider, os.path.normcase(str(Path(self.config_scope or os.environ.get(var) or default).expanduser().resolve()))


HOMES = {"codex": ("CODEX_HOME", "~/.codex"), "claude": ("CLAUDE_CONFIG_DIR", "~/.claude"), "agy": (None, "")}
CLI_LABELS = {"codex": "Codex", "claude": "Claude Code", "agy": "Agy"}
ANSI = re.compile(r"\x1b\[[0-9;?]*[ -/]*[@-~]")
MAX_LINE_BYTES = 2 * 1024 * 1024


def _candidate_executables(provider: str) -> list[str]:
    found: list[str] = []
    for name in (provider, f"{provider}.exe", f"{provider}.cmd", f"{provider}.ps1"):
        hit = shutil.which(name)
        if hit:
            found.append(hit)
    home = Path.home()
    local_app = Path(os.environ.get("LOCALAPPDATA") or home / "AppData" / "Local")
    roaming_app = Path(os.environ.get("APPDATA") or home / "AppData" / "Roaming")
    extras = {
        "claude": [home / ".local" / "bin" / "claude.exe", local_app / "Programs" / "claude" / "claude.exe"],
        "agy": [local_app / "agy" / "bin" / "agy.exe", local_app / "Programs" / "agy" / "agy.exe"],
        "codex": [roaming_app / "npm" / "codex.cmd", roaming_app / "npm" / "codex.ps1"],
    }
    for path in extras.get(provider, ()):
        if path.is_file():
            found.append(str(path))
    seen: set[str] = set()
    unique: list[str] = []
    for item in found:
        key = os.path.normcase(str(Path(item).expanduser().resolve()))
        if key not in seen:
            seen.add(key)
            unique.append(str(Path(item).expanduser().resolve()))
    return unique


def discover_installed_clis() -> list[dict]:
    """Detect installed AI CLIs on this machine so users do not configure paths manually."""
    detected: list[dict] = []
    for provider in ("codex", "claude", "agy"):
        for candidate in _candidate_executables(provider):
            try:
                launch_spec(Profile(id="detect", provider=provider, executable=candidate), ["--version"])
            except AgentError:
                continue
            detected.append({
                "name": CLI_LABELS[provider],
                "provider": provider,
                "executable": candidate,
                "policy": "auto",
            })
            break
    return detected


def launch_spec(profile: Profile, args: list[str]) -> tuple[list[str], dict[str, str]]:
    target = profile.executable or shutil.which(profile.provider) or shutil.which(f"{profile.provider}.ps1")
    if not target:
        raise AgentError("CLI_UNAVAILABLE", f"{profile.provider} CLI is not installed")
    file = Path(target).expanduser().resolve()
    if not file.is_file():
        raise AgentError("CLI_UNAVAILABLE", "Configured CLI executable was not found")
    env = dict(os.environ)
    for key in tuple(env):
        if key.upper() in {"OPENAI_API_KEY", "ANTHROPIC_API_KEY", "ANTHROPIC_AUTH_TOKEN", "GEMINI_API_KEY", "GOOGLE_API_KEY"}:
            env.pop(key)
    env.update(NO_COLOR="1", FORCE_COLOR="0", PYTHONUTF8="1")
    var, scope = HOMES[profile.provider][0], profile.credential_scope[1]
    if var:
        env[var] = scope
    suffix = file.suffix.lower()
    if suffix in {".cmd", ".ps1", ".bat"}:
        integration = file.parent / "node_modules" / "@openai" / "codex" / "bin" / "codex.js"
        node = shutil.which("node")
        if profile.provider != "codex" or not integration.is_file() or not node:
            raise AgentError("CLI_UNAVAILABLE", "Configure the CLI executable instead of its shell shim")
        return [node, str(integration), *args], env
    if suffix in {".js", ".mjs"}:
        node = shutil.which("node")
        if not node:
            raise AgentError("CLI_UNAVAILABLE", "Node.js is required by the configured CLI")
        return [node, str(file), *args], env
    return [str(file), *args], env


async def spawn(profile: Profile, args: list[str], *, cwd: Path | None = None) -> asyncio.subprocess.Process:
    cmd, env = launch_spec(profile, args)
    options = paths.popen_group()
    if os.name == "nt":
        options["creationflags"] |= subprocess.CREATE_NO_WINDOW
    try:
        return await asyncio.create_subprocess_exec(*cmd, stdin=asyncio.subprocess.PIPE,
                                                    stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE,
                                                    cwd=cwd, env=env, limit=MAX_LINE_BYTES, **options)
    except OSError as exc:
        raise AgentError("CLI_UNAVAILABLE", f"Could not start {profile.provider} CLI") from exc


async def terminate(process: asyncio.subprocess.Process) -> None:
    if process.returncode is not None:
        return
    if process.stdin and not process.stdin.is_closing():
        process.stdin.close()
    try:
        await asyncio.wait_for(process.wait(), 0.5)
    except TimeoutError:
        await asyncio.to_thread(paths.kill_tree, process)
        await process.wait()


async def command(profile: Profile, args: list[str], *, timeout: float = 15) -> tuple[int, str, str]:
    process = await spawn(profile, args)
    try:
        out, err = await asyncio.wait_for(process.communicate(), timeout)
        if len(out) + len(err) > MAX_LINE_BYTES:
            raise AgentError("CLI_PROTOCOL_ERROR", "CLI output exceeded the size limit")
        return process.returncode, ANSI.sub("", out.decode("utf-8", "replace")), ANSI.sub("", err.decode("utf-8", "replace"))
    except TimeoutError as exc:
        raise AgentError("CLI_TIMEOUT", f"{profile.provider} CLI did not respond") from exc
    finally:
        await terminate(process)


async def drain(stream: asyncio.StreamReader) -> None:
    while await stream.read(8192):
        pass


async def read_json_line(stream: asyncio.StreamReader) -> dict | None:
    try:
        raw = await stream.readline()
    except ValueError as exc:
        raise AgentError("CLI_PROTOCOL_ERROR", "CLI frame exceeded the size limit") from exc
    if not raw:
        return None
    try:
        value = json.loads(raw.decode("utf-8-sig"))
    except (UnicodeError, ValueError) as exc:
        raise AgentError("CLI_PROTOCOL_ERROR", "CLI produced an invalid JSON frame") from exc
    if not isinstance(value, dict):
        raise AgentError("CLI_PROTOCOL_ERROR", "CLI frame must be an object")
    return value


async def send_json(stream: asyncio.StreamWriter, payload: dict) -> None:
    raw = (json.dumps(payload, ensure_ascii=False, allow_nan=False) + "\n").encode()
    if len(raw) > MAX_LINE_BYTES:
        raise AgentError("CLI_PROTOCOL_ERROR", "CLI input exceeded the size limit")
    stream.write(raw)
    await stream.drain()


class RpcClient:
    def __init__(self, process: asyncio.subprocess.Process, *, versioned: bool,
                 handle_request: Callable[[str, dict], Awaitable[dict]] | None = None):
        self.process = process
        self.versioned = versioned
        self.handle_request = handle_request
        self.notifications = asyncio.Queue()
        self.pending: dict[int, asyncio.Future] = {}
        self.next_id = 0
        self.requests: set[asyncio.Task] = set()
        self.read_task = asyncio.create_task(self._read())
        self.stderr_task = asyncio.create_task(drain(process.stderr))

    async def _send(self, frame: dict) -> None:
        if self.versioned:
            frame = {"jsonrpc": "2.0", **frame}
        try:
            await send_json(self.process.stdin, frame)
        except (BrokenPipeError, ConnectionResetError) as exc:
            raise AgentError("CLI_DISCONNECTED", "CLI subprocess disconnected") from exc

    async def request(self, method: str, params: dict | None = None, *, timeout: float = 25):
        self.next_id += 1
        key = self.next_id
        future = asyncio.get_running_loop().create_future()
        self.pending[key] = future
        try:
            await self._send({"id": key, "method": method, **({"params": params} if params is not None else {})})
            return await asyncio.wait_for(future, timeout)
        except TimeoutError as exc:
            raise AgentError("CLI_TIMEOUT", f"CLI did not respond to {method}") from exc
        finally:
            self.pending.pop(key, None)

    async def notify(self, method: str, params: dict | None = None):
        await self._send({"method": method, **({"params": params} if params is not None else {})})

    async def _server_request(self, frame: dict) -> None:
        try:
            if self.handle_request is None:
                raise ValueError("Unsupported callback")
            result = await self.handle_request(frame["method"], frame.get("params") or {})
        except (AgentError, ValueError, KeyError):
            reply = {"error": {"code": -32601, "message": "Callback is unavailable"}}
        else:
            reply = {"result": result}
        try:
            await self._send({"id": frame["id"], **reply})
        except AgentError:
            return

    async def _read(self) -> None:
        error = AgentError("CLI_DISCONNECTED", "CLI subprocess closed its response stream")
        try:
            while frame := await read_json_line(self.process.stdout):
                key = frame.get("id")
                if "method" in frame:
                    if "id" not in frame:
                        self.notifications.put_nowait(frame)
                    else:
                        task = asyncio.create_task(self._server_request(frame))
                        self.requests.add(task)
                        task.add_done_callback(self.requests.discard)
                elif (future := self.pending.get(key)) is not None and not future.done():
                    if "error" in frame:
                        future.set_exception(AgentError("CLI_REQUEST_REJECTED", "CLI rejected the requested operation"))
                    else:
                        future.set_result(frame.get("result"))
        except AgentError as exc:
            error = exc
        finally:
            for future in self.pending.values():
                if not future.done():
                    future.set_exception(error)
            self.notifications.put_nowait(error)

    async def event(self):
        item = await self.notifications.get()
        if isinstance(item, AgentError):
            raise item
        return item

    async def close(self) -> None:
        for task in self.requests.copy():
            task.cancel()
        await asyncio.gather(*self.requests, return_exceptions=True)
        await terminate(self.process)
        await asyncio.gather(self.read_task, self.stderr_task, return_exceptions=True)
