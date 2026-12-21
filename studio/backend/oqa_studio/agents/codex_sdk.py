from __future__ import annotations

import asyncio
import os
from contextlib import asynccontextmanager
from pathlib import Path

from openai_codex import CodexError
from openai_codex.client import CodexClient, CodexConfig
from openai_codex.models import UnknownNotification
from pydantic import BaseModel, RootModel

from .transport import AgentError, Profile, launch_spec


class JsonResult(RootModel[dict]):
    """Keep wire fields used by Studio's policy and event adapters."""


class CodexSession:
    def __init__(self, client: CodexClient):
        self.client = client
        self.version: str | None = None

    async def request(self, method: str, params: dict | None = None, *, timeout: float = 25) -> dict:
        result = await self._call(self.client.request, method, params, response_model=JsonResult, timeout=timeout)
        return result.root

    async def start_turn(self, thread_id: str, inputs: list[dict], params: dict) -> str:
        started = await self._call(self.client.turn_start, thread_id, inputs, params, timeout=25)
        return started.turn.id

    async def events(self, turn_id: str):
        sources = ((self.client.next_notification, ()), (self.client.next_turn_notification, (turn_id,)))
        pending = {asyncio.create_task(self._call(method, *args)): (method, args) for method, args in sources}
        try:
            while True:
                ready, _ = await asyncio.wait(pending, return_when=asyncio.FIRST_COMPLETED)
                for task in tuple(pending):
                    if task not in ready:
                        continue
                    method, args = pending.pop(task)
                    event = task.result()
                    payload = event.payload
                    if isinstance(payload, UnknownNotification):
                        payload = payload.params
                    elif isinstance(payload, BaseModel):
                        payload = payload.model_dump(mode="json", by_alias=True, exclude_none=True)
                    yield {"method": event.method, "params": payload}
                    pending[asyncio.create_task(self._call(method, *args))] = (method, args)
        finally:
            for task in pending:
                task.cancel()
            await asyncio.gather(*pending, return_exceptions=True)

    async def wait_for_login(self, login_id: str) -> bool:
        result = await self._call(self.client.wait_for_login_completed, login_id)
        return result.success

    @staticmethod
    async def _call(method, *args, timeout=None, **kwargs):
        try:
            return await asyncio.wait_for(asyncio.to_thread(method, *args, **kwargs), timeout)
        except TimeoutError as exc:
            raise AgentError("CLI_TIMEOUT", "Codex SDK did not respond") from exc
        except OSError as exc:
            raise AgentError("CLI_UNAVAILABLE", "Could not start or connect to Codex") from exc
        except (CodexError, ValueError) as exc:
            raise AgentError("CLI_REQUEST_REJECTED", "Codex SDK could not complete the requested operation") from exc


@asynccontextmanager
async def codex_session(profile: Profile, *, cwd: Path | None = None):
    argv, env = launch_spec(profile, [])
    env.update({key: "" for key in os.environ.keys() - env.keys()})
    config = CodexConfig(
        codex_bin=argv[0] if len(argv) == 1 else None,
        launch_args_override=(*argv, "app-server", "--listen", "stdio://") if len(argv) > 1 else None,
        cwd=str(cwd) if cwd else None,
        env=env,
        client_name="oqa-studio",
        client_title="OQA Studio",
    )
    client = CodexClient(config, approval_handler=_deny_approval)
    session = CodexSession(client)
    try:
        await session._call(client.start, timeout=10)
        info = await session._call(client.initialize, timeout=25)
        session.version = (info.serverInfo.version if info.serverInfo else None) or info.userAgent
        yield session
    finally:
        await asyncio.to_thread(client.close)


def _deny_approval(method: str, _params: dict | None) -> dict:
    if method in {"item/commandExecution/requestApproval", "item/fileChange/requestApproval"}:
        return {"decision": "decline"}
    raise ValueError("Studio does not allow Codex approval requests")
