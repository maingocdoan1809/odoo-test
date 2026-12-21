from __future__ import annotations

import asyncio
from dataclasses import dataclass
import json
import os
from pathlib import Path
import re
from urllib.parse import urlsplit
from uuid import uuid4

import oqa

from ..persistence.repositories import utc_ms
from .adapters import ADAPTERS
from .codex_sdk import codex_session
from .transport import ANSI, AgentError, Profile, command, spawn, terminate


LOGIN_TIMEOUT = 5 * 60
LOGIN_ARGS = {"claude": ["auth", "login"], "agy": ["login", "--no-browser"]}
STATUS_ARGS = {"claude": ["auth", "status"], "agy": ["login", "--status"]}
LOGOUT_ARGS = {"claude": ["auth", "logout"], "agy": ["logout"]}
LOGIN_HOSTS = {"codex": {"auth.openai.com"}, "claude": {"claude.ai", "claude.com", "console.anthropic.com", "platform.claude.com"},
               "agy": {"accounts.google.com"}}


def mask_account(text: str | None) -> str | None:
    if not text or not re.fullmatch(r"[^@\s]+@[^@\s]+", text):
        return None
    local, domain = text.split("@", 1)
    return f"{local[0]}***@{domain}"


def auth_state(provider: str, code: int, stdout: str, stderr: str) -> dict:
    if provider == "claude":
        try:
            data = json.loads(stdout)
        except ValueError:
            return {"status": "unknown"}
        if not isinstance(data, dict) or not isinstance(data.get("loggedIn"), bool):
            return {"status": "unknown"}
        auth = str(data.get("authMethod") or "").lower()
        connected = data["loggedIn"] and "key" not in auth
        return {"status": "logged_in" if connected else "logged_out", "account": mask_account(data.get("email"))}
    output = stdout + "\n" + stderr
    if code == 0 and "signed in" in output.casefold():
        address = re.search(r"signed in as\s+(\S+)", output, re.I)
        return {"status": "logged_in", "account": mask_account(address[1] if address else None)}
    if code == 1:
        return {"status": "logged_out"}
    return {"status": "unknown"}


async def _codex_identity(session) -> dict:
    response = await session.request("account/read", {"refreshToken": False})
    account = response.get("account") or {}
    if account.get("type") != "chatgpt":
        return {"status": "logged_out"}
    return {"status": "logged_in", "account": mask_account(account.get("email"))}


def skill_file(profile: Profile) -> Path | None:
    explicit = os.environ.get("OQA_STUDIO_PLUGIN_DIR")
    if explicit:
        path = Path(explicit).expanduser() / "skills" / "odoo-test" / "SKILL.md"
        if path.is_file():
            return path
    scope = Path(profile.credential_scope[1]) if profile.provider != "agy" else Path.home() / ".gemini" / "config"
    names = ("plugins/cache/*/odoo-test/*/skills/odoo-test/SKILL.md", "plugins/odoo-test/skills/odoo-test/SKILL.md",
             "skills/odoo-test/SKILL.md")
    for pattern in names:
        for path in sorted(scope.glob(pattern), key=lambda item: item.stat().st_mtime, reverse=True):
            if path.is_file():
                return path
    # Claude/Agy installations can use their shared agent skills in addition to per-profile roots.
    if profile.provider == "agy":
        for folder in (Path.home() / ".gemini" / "antigravity-cli", Path.home() / ".agents"):
            for pattern in names:
                if match := next((item for item in folder.glob(pattern) if item.is_file()), None):
                    return match
    return None


def skill_version(path: Path | None) -> str | None:
    if path is None:
        return None
    root = path.parent.parent.parent
    for manifest in (root / "plugin.json", root / ".codex-plugin" / "plugin.json", root / ".claude-plugin" / "plugin.json"):
        if manifest.is_file():
            try:
                data = json.loads(manifest.read_text(encoding="utf-8-sig"))
                if isinstance(data, dict) and isinstance(data.get("version"), str):
                    return data["version"]
            except (OSError, ValueError):
                continue
    return root.name


def engine_plugin_version() -> str | None:
    manifest = Path(oqa.__file__).resolve().parents[1] / "plugin.json"
    try:
        data = json.loads(manifest.read_text(encoding="utf-8-sig"))
        return data.get("version") if isinstance(data, dict) else None
    except (OSError, ValueError):
        return None


def config_from_row(row: dict) -> Profile:
    return Profile(**{key: row.get(key) for key in ("id", "provider", "executable", "config_scope", "model", "effort", "policy")})


@dataclass
class Attempt:
    id: str
    profile: Profile
    expires_at: int
    status: str = "starting"
    url: str | None = None
    device_code: str | None = None
    detail: str | None = None
    process: asyncio.subprocess.Process | None = None
    task: asyncio.Task | None = None
    submitted: bool = False

    def view(self) -> dict:
        return {"id": self.id, "profileId": self.profile.id, "status": self.status, "expiresAt": self.expires_at,
                "url": self.url, "deviceCode": self.device_code, "pasteBack": self.profile.provider != "codex",
                "detail": self.detail}

    def parse(self, output: str) -> None:
        for match in re.finditer(r"https://[^\s<>]+", output):
            candidate = match[0].rstrip(")]},.;'")
            try:
                url = urlsplit(candidate)
                if url.hostname in LOGIN_HOSTS[self.profile.provider] and not url.username and not url.password:
                    self.url = candidate
            except ValueError:
                continue
        if self.profile.provider == "codex":
            code = re.search(r"\bone[- ]time code\b[^\n]*(?:\n\s*)?\b([A-Z0-9]{4}-[A-Z0-9]{4,6})\b", output, re.I)
            if code:
                self.device_code = code[1].upper()
        if self.url and (self.profile.provider != "codex" or self.device_code):
            self.status = "waiting"


class Accounts:
    def __init__(self):
        self.attempts: dict[str, Attempt] = {}

    async def probe(self, profile: Profile) -> dict:
        try:
            if profile.provider == "codex":
                async with codex_session(profile) as session:
                    identity, version = await _codex_identity(session), session.version or ""
            else:
                code, version, _ = await command(profile, ["--version"])
                if code != 0:
                    raise AgentError("CLI_UNAVAILABLE", "CLI version command was unsuccessful")
                status = await command(profile, STATUS_ARGS[profile.provider])
                identity = auth_state(profile.provider, *status)
        except AgentError as error:
            return {"status": "not_installed" if error.code == "CLI_UNAVAILABLE" else "error",
                    "detail": str(error), "checkedAt": utc_ms()}
        skill = skill_file(profile)
        current, expected = skill_version(skill), engine_plugin_version()
        return {**identity, "version": version.strip().splitlines()[0][:100] if version.strip() else None,
                "checkedAt": utc_ms(), "skillVersion": current,
                "detail": f"Plugin OQA {current} cần đồng bộ với bản engine {expected}." if current and expected and current != expected else None,
                "capabilities": {"resume": True, "summary": profile.provider == "codex", "toolStream": True,
                                 "usage": True, "limits": profile.provider != "claude", "mcp": True, "cancel": True,
                                 "pluginDiscovery": skill is not None, "interactiveApproval": profile.provider == "agy",
                                 "steering": False}}

    def start(self, profile: Profile) -> dict:
        self._prune()
        if any(a.profile.credential_scope == profile.credential_scope and a.status in {"starting", "waiting"}
               for a in self.attempts.values()):
            raise AgentError("LOGIN_IN_PROGRESS", "A login already uses this credential scope")
        attempt = Attempt(uuid4().hex, profile, utc_ms() + LOGIN_TIMEOUT * 1000)
        self.attempts[attempt.id] = attempt
        attempt.task = asyncio.create_task(self._login(attempt))
        return attempt.view()

    @staticmethod
    async def _login(attempt: Attempt) -> None:
        parts = {0: "", 1: ""}

        async def consume(index, reader):
            while chunk := await reader.read(2048):
                parts[index] = (parts[index] + ANSI.sub("", chunk.decode("utf-8", "replace")))[-8192:]
                attempt.parse("\n".join(parts.values()))

        try:
            if attempt.profile.provider == "codex":
                async with asyncio.timeout(LOGIN_TIMEOUT):
                    await Accounts._login_codex(attempt)
                return
            attempt.process = await spawn(attempt.profile, LOGIN_ARGS[attempt.profile.provider])
            async with asyncio.timeout(LOGIN_TIMEOUT):
                await asyncio.gather(consume(0, attempt.process.stdout), consume(1, attempt.process.stderr))
                cli_result = await attempt.process.wait()
                if cli_result == 0:
                    status = await command(attempt.profile, STATUS_ARGS[attempt.profile.provider])
                    attempt.status = "complete" if auth_state(attempt.profile.provider, *status)["status"] == "logged_in" else "failed"
                else:
                    attempt.status = "failed"
                if attempt.status == "failed":
                    attempt.detail = "CLI did not confirm login. Check the provider account and try again."
        except AgentError as error:
            attempt.status = "failed"
            attempt.detail = str(error)
        except TimeoutError:
            attempt.status = "expired"
        except asyncio.CancelledError:
            attempt.status = "cancelled"
            raise
        finally:
            attempt.device_code = None
            attempt.url = None
            if attempt.process:
                await terminate(attempt.process)

    @staticmethod
    async def _login_codex(attempt: Attempt) -> None:
        async with codex_session(attempt.profile) as session:
            login = await session.request("account/login/start", {"type": "chatgptDeviceCode"})
            login_id = login.get("loginId")
            if login.get("type") != "chatgptDeviceCode" or not login_id:
                raise AgentError("LOGIN_FAILED", "Codex did not return a device login")
            success = False
            try:
                attempt.parse(f"{login.get('verificationUrl', '')}\nOne-time code: {login.get('userCode', '')}")
                if attempt.status != "waiting":
                    raise AgentError("LOGIN_FAILED", "Codex returned an invalid device login URL or code")
                success = await session.wait_for_login(login_id)
                success = success and (await _codex_identity(session))["status"] == "logged_in"
                attempt.status = "complete" if success else "failed"
                if not success:
                    attempt.detail = "Codex did not confirm login. Check the provider account and try again."
            finally:
                if not success:
                    try:
                        await session.request("account/login/cancel", {"loginId": login_id}, timeout=5)
                    except AgentError:
                        pass

    def _attempt(self, attempt_id: str) -> Attempt:
        if attempt_id not in self.attempts:
            raise AgentError("LOGIN_NOT_FOUND", "Login attempt was not found")
        return self.attempts[attempt_id]

    def _prune(self) -> None:
        now = utc_ms()
        for attempt in list(self.attempts.values()):
            if attempt.task and attempt.task.done() and attempt.expires_at + 15 * 60 * 1000 < now:
                self.attempts.pop(attempt.id, None)

    def get(self, attempt_id: str) -> dict:
        return self._attempt(attempt_id).view()

    async def complete(self, attempt_id: str, value: str) -> dict:
        attempt = self._attempt(attempt_id)
        if attempt.status != "waiting" or attempt.profile.provider == "codex" or attempt.submitted:
            raise AgentError("INVALID_LOGIN_STATE", "This attempt is not waiting for a pasted authorization code")
        if not value.strip() or len(value) > 4096 or any(c in value for c in "\n\r\x00"):
            raise AgentError("INVALID_LOGIN_CODE", "Expected one authorization code or callback URL")
        attempt.submitted = True
        try:
            attempt.process.stdin.write((value.strip() + "\n").encode("utf-8"))
            await attempt.process.stdin.drain()
        except (BrokenPipeError, ConnectionResetError) as exc:
            raise AgentError("INVALID_LOGIN_STATE", "Login process is no longer accepting input") from exc
        return attempt.view()

    async def cancel(self, attempt_id: str) -> None:
        attempt = self._attempt(attempt_id)
        if attempt.task and not attempt.task.done():
            attempt.task.cancel()
            await asyncio.gather(attempt.task, return_exceptions=True)
            attempt.status = "cancelled"

    async def logout(self, profile: Profile, *, busy: bool = False) -> None:
        if busy or any(a.profile.credential_scope == profile.credential_scope and a.status in {"starting", "waiting"}
                       for a in self.attempts.values()):
            raise AgentError("PROFILE_BUSY", "A running job or login is using this credential scope")
        if profile.provider == "codex":
            async with codex_session(profile) as session:
                await session.request("account/logout")
                if (await _codex_identity(session))["status"] != "logged_out":
                    raise AgentError("CLI_LOGOUT_FAILED", "Codex did not confirm logout")
            return
        code, _, _ = await command(profile, LOGOUT_ARGS[profile.provider])
        if code != 0:
            raise AgentError("CLI_LOGOUT_FAILED", "CLI logout failed")
        status = await command(profile, STATUS_ARGS[profile.provider])
        if auth_state(profile.provider, *status)["status"] != "logged_out":
            raise AgentError("CLI_LOGOUT_FAILED", "CLI did not confirm logout")

    async def models(self, profile: Profile) -> list[dict]:
        return await ADAPTERS[profile.provider].models(profile)

    async def limits(self, profile: Profile) -> dict:
        return await ADAPTERS[profile.provider].limits(profile)

    async def close(self) -> None:
        await asyncio.gather(*(self.cancel(identifier) for identifier in tuple(self.attempts)), return_exceptions=True)
