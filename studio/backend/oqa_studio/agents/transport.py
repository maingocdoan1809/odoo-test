from __future__ import annotations

import asyncio
from dataclasses import dataclass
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
