from __future__ import annotations

import asyncio
from contextlib import asynccontextmanager
from pathlib import Path

from acp import PROTOCOL_VERSION, RequestError, connect_to_agent
from acp.schema import Implementation, RequestPermissionResponse
from pydantic import ValidationError

from .transport import AgentError, Profile, drain, spawn, terminate


class AgyClient:
    def __init__(self, *, update=None, permission=None):
        self.update = update
        self.permission = permission

    def on_connect(self, _connection):
        pass

    async def session_update(self, session_id, update, **_metadata):
        if self.update is not None:
            self.update(session_id, update.model_dump(mode="json", by_alias=True, exclude_none=True))

    async def request_permission(self, options, session_id, tool_call, **_metadata):
        decision = "decline"
        trusted = (tool_call.field_meta or {}).get("serverName") == "oqa_studio"
        if trusted and self.permission is not None:
            decision = await self.permission(session_id, tool_call.tool_call_id, tool_call.title or "OQA")
        kind = {"accept": "allow_once", "decline": "reject_once"}.get(decision)
        selected = next((option.option_id for option in options if option.kind == kind), None)
        choice = {"outcome": "selected", "optionId": selected} if selected else {"outcome": "cancelled"}
        return RequestPermissionResponse.model_validate({"outcome": choice})


async def acp_call(awaitable, *, timeout: float = 25):
    try:
        return await asyncio.wait_for(awaitable, timeout)
    except TimeoutError as exc:
        raise AgentError("CLI_TIMEOUT", "Antigravity ACP did not respond") from exc
    except (RequestError, ValidationError, OSError) as exc:
        raise AgentError("CLI_REQUEST_REJECTED", "Antigravity ACP could not complete the requested operation") from exc


@asynccontextmanager
async def agy_session(profile: Profile, client: AgyClient, *, cwd: Path | None = None):
    process = await spawn(
        profile, ["acp", "--disable-telemetry", "--sandbox", "--include-default-customizations=false"], cwd=cwd,
    )
    stderr = asyncio.create_task(drain(process.stderr))
    try:
        conn = connect_to_agent(client, process.stdin, process.stdout, use_unstable_protocol=True)
        async with conn:
            info = await acp_call(conn.initialize(
                PROTOCOL_VERSION, client_info=Implementation(name="oqa-studio", version="1.0.0"),
            ))
            if info.protocol_version != PROTOCOL_VERSION:
                raise AgentError("CLI_PROTOCOL_ERROR", "Antigravity returned an unsupported ACP protocol version")
            yield conn, info
    finally:
        await terminate(process)
        await asyncio.gather(stderr, return_exceptions=True)
