from __future__ import annotations

import asyncio
from collections.abc import Awaitable, Callable
from contextlib import aclosing
from dataclasses import dataclass
from datetime import datetime
import json
from pathlib import Path
import re

from ..persistence.repositories import utc_ms
from .agy_sdk import AgyClient, acp_call, agy_session
from .codex_sdk import CodexSession, codex_session
from .transport import AgentError, Profile, command


Emit = Callable[[str, dict], None]
Bind = Callable[[str], None]
Permission = Callable[[str, str], Awaitable[str]]
TURN_TIMEOUT = 30 * 60


@dataclass(frozen=True)
class McpServer:
    command: str
    args: list[str]
    env: dict[str, str]

    def stdio(self) -> dict:
        return {"command": self.command, "args": self.args, "env": self.env}


@dataclass(frozen=True)
class Turn:
    prompt: str
    cwd: Path
    conversation_id: str | None
    emit: Emit
    bind: Bind
    cancel: asyncio.Event
    bridge: McpServer | None = None
    permission: Permission | None = None


@dataclass(frozen=True)
class TurnResult:
    conversation_id: str
    text: str


def _bind(turn: Turn, conversation_id: str | None) -> str:
    if not conversation_id or (turn.conversation_id and turn.conversation_id != conversation_id):
        raise AgentError("AI_RESUME_UNAVAILABLE", "CLI did not confirm the expected conversation ID")
    turn.bind(conversation_id)
    return conversation_id


def _window(value) -> list[dict]:
    if not isinstance(value, dict):
        return []
    result = []
    for key in ("primary", "secondary"):
        item = value.get(key) or {}
        used = item.get("usedPercent")
        if not isinstance(used, (float, int)):
            continue
        minutes = item.get("windowDurationMins")
        label = {300: "5 giờ", 10080: "7 ngày"}.get(minutes, f"{minutes} phút" if minutes else key)
        reset = item.get("resetsAt")
        result.append({"label": label, "usedPercent": max(0, used),
                       "resetAt": int(reset * 1000) if isinstance(reset, (int, float)) else None})
    return result


def _limits(provider: str, windows: list[dict]) -> dict:
    return {"availability": "available" if windows else "unavailable", "windows": windows,
            "timestamp": utc_ms(), "provider": provider}


def _usage(provider: str, recent=None, total=None, used=None, size=None) -> dict:
    values = {"turnTokens": recent, "sessionTokens": total, "contextUsed": used, "contextWindow": size}
    normalized = {key: value for key, value in values.items() if isinstance(value, int) and value >= 0}
    return {"availability": "available" if normalized else "unavailable", "timestamp": utc_ms(),
            "provider": provider, **normalized}


def _tool(emit: Emit, item: dict, *, complete: bool) -> None:
    tool_id = item.get("id") or item.get("toolCallId")
    if tool_id:
        name = item.get("name") or item.get("tool") or item.get("title") or item.get("type") or "tool"
        emit("agent.tool.completed" if complete else "agent.tool.started", {
            "toolCallId": str(tool_id), "name": str(name)[:160], "status": str(item.get("status", "completed" if complete else "running"))})


def _plan(emit: Emit, values: list) -> None:
    states = {"inProgress": "running", "in_progress": "running", "running": "running", "completed": "completed"}
    emit("agent.plan.updated", {"steps": [{"text": str(item.get("step") or item.get("content") or ""),
                                          "status": states.get(item.get("status"), "pending")}
                                         for item in values if isinstance(item, dict)]})


async def _cancel_race(run: Awaitable, turn: Turn, interrupt: Callable[[], Awaitable]):
    work = asyncio.ensure_future(run)
    stop = asyncio.create_task(turn.cancel.wait())
    try:
        async with asyncio.timeout(TURN_TIMEOUT):
            done, _ = await asyncio.wait({work, stop}, return_when=asyncio.FIRST_COMPLETED)
            if stop in done:
                try:
                    await interrupt()
                except AgentError:
                    pass
                raise AgentError("TURN_CANCELLED", "AI turn was cancelled")
            return await work
    except TimeoutError as exc:
        raise AgentError("CLI_TIMEOUT", "AI turn exceeded its deadline") from exc
    finally:
        stop.cancel()
        if not work.done():
            work.cancel()
        await asyncio.gather(work, stop, return_exceptions=True)


class CodexAdapter:
    async def models(self, profile: Profile) -> list[dict]:
        async with codex_session(profile) as session:
            result = await session.request("model/list", {"limit": 100})
            return [{"id": item.get("model") or item["id"], "label": item.get("displayName") or item["id"],
                     "efforts": [entry["reasoningEffort"] for entry in item.get("supportedReasoningEfforts", []) if entry.get("reasoningEffort")]}
                    for item in result.get("data", []) if not item.get("hidden")]

    async def limits(self, profile: Profile) -> dict:
        async with codex_session(profile) as session:
            result = await session.request("account/rateLimits/read")
            return _limits("codex", _window(result.get("rateLimits")))

    async def turn(self, profile: Profile, turn: Turn) -> TurnResult:
        async with codex_session(profile, cwd=turn.cwd) as rpc:
            effective = await rpc.request("config/read", {"cwd": str(turn.cwd), "includeLayers": False})
            configured = (effective.get("config") or {}).get("mcp_servers") or {}
            servers = {name: {"enabled": False, **({"url": item["url"]} if item.get("url") else {"command": item.get("command", "")})}
                       for name, item in configured.items()}
            if turn.bridge:
                servers["oqa_studio"] = {**turn.bridge.stdio(), "default_tools_approval_mode": "approve"}
            params = {"cwd": str(turn.cwd), "sandbox": "read-only", "approvalPolicy": "never",
                      "config": {"mcp_servers": servers, "web_search": "disabled"}}
            if profile.model:
                params["model"] = profile.model
            if turn.conversation_id:
                params["threadId"] = turn.conversation_id
                params["excludeTurns"] = True
            opened = await rpc.request("thread/resume" if turn.conversation_id else "thread/start", params)
            sandbox = opened.get("sandbox") or {}
            if (sandbox.get("type") != "readOnly" or sandbox.get("networkAccess", False)
                    or opened.get("approvalPolicy") != "never"):
                raise AgentError("CLI_POLICY_UNAVAILABLE", "Codex did not confirm the required read-only tool policy")
            cid = _bind(turn, (opened.get("thread") or {}).get("id"))
            start = {"summary": "auto", "approvalPolicy": "never",
                     "sandboxPolicy": {"type": "readOnly", "networkAccess": False}}
            if profile.effort:
                start["effort"] = profile.effort
            if turn.cancel.is_set():
                raise AgentError("TURN_CANCELLED", "AI turn was cancelled")
            tid = await rpc.start_turn(cid, [{"type": "text", "text": turn.prompt, "text_elements": []}], start)
            text = await _cancel_race(self._events(rpc, turn.emit, cid, tid), turn,
                                      lambda: rpc.request("turn/interrupt", {"threadId": cid, "turnId": tid}, timeout=5))
            return TurnResult(cid, text)

    @staticmethod
    async def _events(rpc: CodexSession, emit: Emit, cid: str, tid: str) -> str:
        final = ""
        async with aclosing(rpc.events(tid)) as notifications:
            async for frame in notifications:
                method, p = frame["method"], frame.get("params") or {}
                if p.get("threadId", cid) != cid or p.get("turnId", tid) != tid:
                    continue
                if method == "item/agentMessage/delta":
                    emit("agent.message.delta", {"messageId": p["itemId"], "text": p["delta"]})
                elif method == "item/reasoning/summaryTextDelta":
                    emit("agent.summary.delta", {"itemId": p["itemId"], "text": p["delta"]})
                elif method in {"item/started", "item/completed"}:
                    item = p.get("item") or {}
                    done = method == "item/completed"
                    if item.get("type") == "agentMessage" and done and item.get("text"):
                        final = str(item["text"])
                        emit("agent.message.final", {"messageId": item["id"], "text": final})
                    elif item.get("type") in {"mcpToolCall", "dynamicToolCall", "commandExecution", "fileChange"}:
                        _tool(emit, item, complete=done)
                elif method == "turn/plan/updated":
                    _plan(emit, p.get("plan") or [])
                elif method == "thread/tokenUsage/updated":
                    tokens = p.get("tokenUsage") or {}
                    emit("agent.usage.updated", _usage("codex", (tokens.get("last") or {}).get("totalTokens"),
                                                        (tokens.get("total") or {}).get("totalTokens"), size=tokens.get("modelContextWindow")))
                elif method == "account/rateLimits/updated":
                    emit("agent.limits.updated", _limits("codex", _window(p.get("rateLimits"))))
                elif method == "turn/completed" and (p.get("turn") or {}).get("id") == tid:
                    if p["turn"].get("status") != "completed":
                        raise AgentError("AI_TURN_FAILED", "Codex did not complete the turn")
                    return final


def _agy_option(options, category: str):
    return next((item for item in options or () if item.category == category or item.id == category), None)


def _agy_values(option) -> list[dict]:
    choices = getattr(option, "options", ()) or ()
    return [item.model_dump() for choice in choices for item in getattr(choice, "options", [choice])]


class AgyAdapter:
    async def models(self, profile: Profile) -> list[dict]:
        async with agy_session(profile, AgyClient()) as (conn, _info):
            opened = await acp_call(conn.new_session(str(Path.cwd())))
            model = _agy_option(opened.config_options, "model")
            catalog = []
            for item in _agy_values(model):
                value = item["value"]
                options = opened.config_options
                if value != model.current_value:
                    updated = await acp_call(conn.set_config_option(model.id, opened.session_id, value))
                    options = updated.config_options
                efforts = _agy_values(_agy_option(options, "thought_level"))
                catalog.append({"id": value, "label": item.get("name") or value,
                                "efforts": [choice["value"] for choice in efforts]})
            return catalog

    async def limits(self, profile: Profile) -> dict:
        code, out, _ = await command(profile, ["usage"])
        windows = []
        if code == 0:
            for group, kind, remaining, reset in re.findall(r"^([^\t]+)\t(Weekly|Five Hour) Limit Remaining\t(\d+)%\t?(\S*)", out, re.M | re.I):
                try:
                    instant = datetime.fromisoformat(reset.replace("Z", "+00:00"))
                    at = int(instant.timestamp() * 1000) if instant.tzinfo else None
                except ValueError:
                    at = None
                windows.append({"label": f"{group} · {'7 ngày' if kind.lower() == 'weekly' else '5 giờ'}",
                                "usedPercent": max(0, 100 - int(remaining)), "resetAt": at})
        return _limits("agy", windows)

    async def turn(self, profile: Profile, turn: Turn) -> TurnResult:
        from acp.schema import EnvVariable, McpServerStdio, TextContentBlock

        message_id = f"agy-{utc_ms()}"
        pieces: list[str] = []
        cid = None
        streaming = False

        def collect(session_id: str, update: dict):
            if not streaming or session_id != cid:
                return
            kind = update.get("sessionUpdate")
            if kind == "agent_message_chunk" and (update.get("content") or {}).get("type") == "text":
                text = update["content"]["text"]
                pieces.append(text)
                turn.emit("agent.message.delta", {"messageId": message_id, "text": text})
            elif kind in {"tool_call", "tool_call_update"}:
                _tool(turn.emit, update, complete=update.get("status") in {"completed", "failed"})
            elif kind == "plan":
                _plan(turn.emit, update.get("entries") or [])
            elif kind == "usage_update":
                usage = ((update.get("_meta") or {}).get("antigravity") or {}).get("turnUsage") or {}
                turn.emit("agent.usage.updated", _usage("agy", usage.get("totalTokens"), used=update.get("used"), size=update.get("size")))

        async def permission(session_id, tool_id, title):
            if session_id == cid and turn.bridge and turn.permission:
                return await turn.permission(tool_id, title)
            return "decline"

        servers = []
        if turn.bridge:
            servers = [McpServerStdio(
                name="oqa_studio", command=turn.bridge.command, args=turn.bridge.args,
                env=[EnvVariable(name=key, value=value) for key, value in turn.bridge.env.items()],
            )]
        async with agy_session(profile, AgyClient(update=collect, permission=permission), cwd=turn.cwd) as (conn, info):
            params = {"cwd": str(turn.cwd), "mcp_servers": servers}
            if turn.conversation_id:
                caps = info.agent_capabilities
                if caps and caps.session_capabilities and caps.session_capabilities.resume:
                    opened = await acp_call(conn.resume_session(session_id=turn.conversation_id, **params))
                elif caps and caps.load_session:
                    opened = await acp_call(conn.load_session(session_id=turn.conversation_id, **params))
                else:
                    raise AgentError("AI_RESUME_UNAVAILABLE", "Agy did not advertise conversation resume or load")
            else:
                opened = await acp_call(conn.new_session(**params))
            cid = _bind(turn, getattr(opened, "session_id", None) or turn.conversation_id)
            options = opened.config_options
            mode = _agy_option(options, "mode")
            if mode and mode.current_value != "default":
                selected = await acp_call(conn.set_config_option(mode.id, cid, "default"))
                options = selected.config_options
                verified = _agy_option(options, "mode")
                if not verified or verified.current_value != "default":
                    raise AgentError("CLI_POLICY_UNAVAILABLE", "Antigravity did not confirm default permission mode")
            elif not mode and opened.modes and opened.modes.current_mode_id != "default":
                await acp_call(conn.set_session_mode(cid, "default"))
            for category, value in (("model", profile.model), ("thought_level", profile.effort)):
                if value:
                    option = _agy_option(options, category)
                    if not option:
                        raise AgentError("CLI_MODEL_UNAVAILABLE", f"Agy cannot set {category} for this conversation")
                    changed = await acp_call(conn.set_config_option(option.id, cid, value))
                    options = changed.config_options
                    confirmed = _agy_option(options, category)
                    if not confirmed or confirmed.current_value != value:
                        raise AgentError("CLI_MODEL_UNAVAILABLE", f"Agy did not confirm the requested {category}")
            if turn.cancel.is_set():
                raise AgentError("TURN_CANCELLED", "AI turn was cancelled")
            streaming = True
            result = await _cancel_race(
                acp_call(conn.prompt(cid, [TextContentBlock(type="text", text=turn.prompt)]), timeout=TURN_TIMEOUT),
                turn, lambda: acp_call(conn.cancel(cid), timeout=5),
            )
            if result.stop_reason not in {"end_turn", "stop_sequence"}:
                raise AgentError("AI_TURN_FAILED", "Agy did not complete the turn")
            text = "".join(pieces)
            if text.lstrip().startswith("⚠ Individual quota reached."):
                raise AgentError("AI_RATE_LIMIT", "Antigravity reported that the selected model has no quota remaining")
            if text:
                turn.emit("agent.message.final", {"messageId": message_id, "text": text})
            return TurnResult(cid, text)


class ClaudeAdapter:
    async def models(self, profile: Profile) -> list[dict]:
        from .claude_catalog import list_claude_models

        return await list_claude_models(profile)

    async def limits(self, profile: Profile) -> dict:
        return _limits("claude", [])

    async def turn(self, profile: Profile, turn: Turn) -> TurnResult:
        from tempfile import TemporaryDirectory

        from .claude_catalog import claude_options

        if turn.cancel.is_set():
            raise AgentError("TURN_CANCELLED", "AI turn was cancelled")
        # Passing a path keeps the scoped bridge credential out of process arguments.
        with TemporaryDirectory(prefix="oqa-claude-", dir=turn.cwd) as directory:
            config = Path(directory) / "mcp.json"
            servers = {"oqa_studio": turn.bridge.stdio()} if turn.bridge else {}
            config.write_text(json.dumps({"mcpServers": servers}), encoding="utf-8")
            options = claude_options(
                profile, cwd=turn.cwd, resume=turn.conversation_id, model=profile.model,
                effort=profile.effort, tools=[], include_partial_messages=True,
                strict_mcp_config=True, mcp_servers=config,
                extra_args={"permission-prompts": "none"},
            )
            from claude_agent_sdk import ClaudeSDKClient, ClaudeSDKError

            try:
                async with ClaudeSDKClient(options=options) as client:
                    async def interrupt():
                        try:
                            await asyncio.wait_for(client.interrupt(), 5)
                        except (ClaudeSDKError, TimeoutError):
                            pass

                    return await _cancel_race(self._stream(client, turn), turn, interrupt)
            except ClaudeSDKError as exc:
                raise AgentError("AI_TURN_FAILED", "Claude SDK did not complete the turn") from exc

    @staticmethod
    async def _stream(client, turn: Turn) -> TurnResult:
        from claude_agent_sdk import (
            AssistantMessage, RateLimitEvent, ResultMessage, StreamEvent,
            SystemMessage, ToolResultBlock, ToolUseBlock, UserMessage,
        )

        cid = None
        message_id = "claude"
        tools: dict[str, dict] = {}
        await client.query(turn.prompt)
        async for message in client.receive_response():
            if isinstance(message, SystemMessage) and message.subtype == "init":
                cid = _bind(turn, message.data.get("session_id"))
            elif isinstance(message, StreamEvent):
                event = message.event
                if event.get("type") == "message_start":
                    message_id = (event.get("message") or {}).get("id") or message_id
                delta = event.get("delta") or {}
                if delta.get("type") == "text_delta":
                    turn.emit("agent.message.delta", {"messageId": message_id, "text": delta.get("text", "")})
            elif isinstance(message, (AssistantMessage, UserMessage)) and isinstance(message.content, list):
                for item in message.content:
                    if isinstance(item, ToolUseBlock):
                        tool = tools[item.id] = {"id": item.id, "name": item.name}
                        _tool(turn.emit, tool, complete=False)
                    elif isinstance(item, ToolResultBlock) and (tool := tools.pop(item.tool_use_id, None)):
                        _tool(turn.emit, {**tool, "status": "failed" if item.is_error else "completed"}, complete=True)
            elif isinstance(message, RateLimitEvent):
                data = message.rate_limit_info
                window = ([{"label": data.rate_limit_type or "quota", "usedPercent": data.utilization * 100,
                            "resetAt": data.resets_at * 1000 if data.resets_at is not None else None}]
                          if data.utilization is not None else [])
                turn.emit("agent.limits.updated", _limits("claude", window))
            elif isinstance(message, ResultMessage):
                if message.is_error or message.subtype != "success":
                    raise AgentError("AI_TURN_FAILED", "Claude did not complete the turn")
                if cid and cid != message.session_id:
                    raise AgentError("AI_RESUME_UNAVAILABLE", "Claude changed the conversation during the turn")
                cid = cid or _bind(turn, message.session_id)
                usage = message.usage or {}
                used = sum(usage.get(k) or 0 for k in ("input_tokens", "output_tokens", "cache_creation_input_tokens", "cache_read_input_tokens"))
                turn.emit("agent.usage.updated", _usage("claude", used if usage else None))
                final = message.result or ""
                if final:
                    turn.emit("agent.message.final", {"messageId": message_id, "text": final})
                return TurnResult(cid, final)
        raise AgentError("CLI_DISCONNECTED", "Claude exited before producing a result")


ADAPTERS = {"codex": CodexAdapter(), "claude": ClaudeAdapter(), "agy": AgyAdapter()}
