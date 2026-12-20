from __future__ import annotations

import asyncio
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from datetime import datetime
import json
from pathlib import Path
import re

from ..persistence.repositories import utc_ms
from .transport import AgentError, Profile, RpcClient, command, drain, read_json_line, spawn, terminate


Emit = Callable[[str, dict], None]
Bind = Callable[[str], None]
Permission = Callable[[str, str], Awaitable[str]]
CLIENT = {"name": "oqa-studio", "version": "1.0.0"}
TURN_TIMEOUT = 30 * 60
AGY_ACP = ["acp", "--disable-telemetry", "--sandbox", "--include-default-customizations=false"]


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
    async def _initialize(self, rpc: RpcClient):
        await rpc.request("initialize", {"clientInfo": CLIENT, "capabilities": {"experimentalApi": True}})
        await rpc.notify("initialized")

    async def models(self, profile: Profile) -> list[dict]:
        rpc = RpcClient(await spawn(profile, ["app-server"]), versioned=False)
        try:
            await self._initialize(rpc)
            result = await rpc.request("model/list", {"limit": 100})
            return [{"id": item.get("model") or item["id"], "label": item.get("displayName") or item["id"],
                     "efforts": [entry["reasoningEffort"] for entry in item.get("supportedReasoningEfforts", []) if entry.get("reasoningEffort")]}
                    for item in result.get("data", []) if not item.get("hidden")]
        finally:
            await rpc.close()

    async def limits(self, profile: Profile) -> dict:
        rpc = RpcClient(await spawn(profile, ["app-server"]), versioned=False)
        try:
            await self._initialize(rpc)
            result = await rpc.request("account/rateLimits/read")
            return _limits("codex", _window(result.get("rateLimits")))
        finally:
            await rpc.close()

    async def turn(self, profile: Profile, turn: Turn) -> TurnResult:
        rpc = RpcClient(await spawn(profile, ["app-server"], cwd=turn.cwd), versioned=False)
        try:
            await self._initialize(rpc)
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
            start = {"threadId": cid, "input": [{"type": "text", "text": turn.prompt, "text_elements": []}],
                     "summary": "auto", "approvalPolicy": "never", "sandboxPolicy": {"type": "readOnly", "networkAccess": False}}
            if profile.effort:
                start["effort"] = profile.effort
            if turn.cancel.is_set():
                raise AgentError("TURN_CANCELLED", "AI turn was cancelled")
            started = await rpc.request("turn/start", start)
            tid = (started.get("turn") or {}).get("id")
            if not tid:
                raise AgentError("CLI_PROTOCOL_ERROR", "Codex omitted the turn ID")
            text = await _cancel_race(self._events(rpc, turn.emit, cid, tid), turn,
                                      lambda: rpc.request("turn/interrupt", {"threadId": cid, "turnId": tid}, timeout=5))
            return TurnResult(cid, text)
        finally:
            await rpc.close()

    @staticmethod
    async def _events(rpc: RpcClient, emit: Emit, cid: str, tid: str) -> str:
        final = ""
        while True:
            frame = await rpc.event()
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


def _agy_options(opened: dict, category: str) -> dict:
    return next((item for item in opened.get("configOptions", []) or []
                 if item.get("category") == category or item.get("id") == category), {})


class AgyAdapter:
    async def _initialize(self, rpc: RpcClient) -> dict:
        return await rpc.request("initialize", {"protocolVersion": 1, "clientCapabilities": {}, "clientInfo": CLIENT})

    async def models(self, profile: Profile) -> list[dict]:
        rpc = RpcClient(await spawn(profile, AGY_ACP), versioned=True)
        try:
            await self._initialize(rpc)
            found = await rpc.request("session/new", {"cwd": str(Path.cwd()), "mcpServers": []})
            model = _agy_options(found, "model")
            values = [option for item in model.get("options", []) for option in item.get("options", [item])]
            if values:
                return [{"id": item["value"], "label": item.get("name", item["value"]), "efforts": []}
                        for item in values if isinstance(item.get("value"), str)]
            return [{"id": item["modelId"], "label": item.get("name", item["modelId"]), "efforts": []}
                    for item in (found.get("models") or {}).get("availableModels", [])]
        finally:
            await rpc.close()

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

    @staticmethod
    async def _permission(turn: Turn, method: str, params: dict) -> dict:
        if method != "session/request_permission":
            raise ValueError("Unsupported ACP request")
        tool = params.get("toolCall") or {}
        # The MCP bridge has its own scoped gates. Built-in shell, filesystem and other requests remain denied.
        trusted = (tool.get("_meta") or {}).get("serverName") == "oqa_studio"
        decision = await turn.permission(str(tool.get("toolCallId") or "request"), str(tool.get("title") or "OQA")) if trusted and turn.permission else "decline"
        wanted = {"accept": "allow_once", "decline": "reject_once"}.get(decision)
        option = next((item.get("optionId") for item in params.get("options", []) if item.get("kind") == wanted), None)
        return {"outcome": {"outcome": "selected", "optionId": option} if option else {"outcome": "cancelled"}}

    async def turn(self, profile: Profile, turn: Turn) -> TurnResult:
        rpc = RpcClient(await spawn(profile, AGY_ACP, cwd=turn.cwd), versioned=True,
                        handle_request=lambda method, params: self._permission(turn, method, params))
        try:
            init = await self._initialize(rpc)
            caps = init.get("agentCapabilities") or {}
            servers = []
            if turn.bridge:
                entry = turn.bridge.stdio()
                servers.append({"type": "stdio", "name": "oqa_studio", **entry,
                                "env": [{"name": key, "value": value} for key, value in entry["env"].items()]})
            params = {"cwd": str(turn.cwd), "mcpServers": servers}
            if turn.conversation_id:
                params["sessionId"] = turn.conversation_id
                if (caps.get("sessionCapabilities") or {}).get("resume"):
                    method = "session/resume"
                elif caps.get("loadSession") or (caps.get("sessionCapabilities") or {}).get("load"):
                    method = "session/load"
                else:
                    raise AgentError("AI_RESUME_UNAVAILABLE", "Agy did not advertise conversation resume or load")
            else:
                method = "session/new"
            opened = await rpc.request(method, params)
            cid = _bind(turn, opened.get("sessionId") or turn.conversation_id)
            modes = opened.get("modes") or {}
            if modes.get("currentModeId") != "default" and any(m.get("id") == "default" for m in modes.get("availableModes", [])):
                await rpc.request("session/set_mode", {"sessionId": cid, "modeId": "default"})
            for category, value in (("model", profile.model), ("thought_level", profile.effort)):
                if value:
                    option = _agy_options(opened, category)
                    if option:
                        await rpc.request("session/set_config_option", {"sessionId": cid, "configId": option["id"], "value": value})
                    elif category == "model" and any(item.get("modelId") == value for item in (opened.get("models") or {}).get("availableModels", [])):
                        await rpc.request("session/set_model", {"sessionId": cid, "modelId": value})
                    else:
                        raise AgentError("CLI_MODEL_UNAVAILABLE", f"Agy cannot set {category} for this conversation")
            content = await _cancel_race(self._prompt(rpc, turn, cid), turn,
                                         lambda: rpc.notify("session/cancel", {"sessionId": cid}))
            return TurnResult(cid, content)
        finally:
            await rpc.close()

    @staticmethod
    async def _prompt(rpc: RpcClient, turn: Turn, cid: str) -> str:
        message_id = f"agy-{utc_ms()}"
        pieces: list[str] = []

        def collect(frame):
            if frame.get("method") != "session/update":
                return
            p = frame.get("params") or {}
            if p.get("sessionId", cid) != cid:
                return
            update = p.get("update") or {}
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

        prompt = asyncio.create_task(rpc.request("session/prompt", {"sessionId": cid,
                                     "prompt": [{"type": "text", "text": turn.prompt}]}, timeout=TURN_TIMEOUT))
        event = asyncio.create_task(rpc.event())
        try:
            while not prompt.done():
                done, _ = await asyncio.wait({prompt, event}, return_when=asyncio.FIRST_COMPLETED)
                if event in done:
                    collect(event.result())
                    event = asyncio.create_task(rpc.event())
            result = await prompt
            if event.done() and not event.cancelled() and event.exception() is None:
                collect(event.result())
            while not rpc.notifications.empty():
                frame = rpc.notifications.get_nowait()
                if isinstance(frame, dict):
                    collect(frame)
            if result.get("stopReason") not in {"end_turn", "stop_sequence"}:
                raise AgentError("AI_TURN_FAILED", "Agy did not complete the turn")
        finally:
            event.cancel()
            prompt.cancel()
            await asyncio.gather(event, prompt, return_exceptions=True)
        text = "".join(pieces)
        if text:
            turn.emit("agent.message.final", {"messageId": message_id, "text": text})
        return text


class ClaudeAdapter:
    async def models(self, profile: Profile) -> list[dict]:
        # CLI print mode has no stable catalog endpoint. A selected model is still forwarded.
        return [{"id": profile.model, "label": profile.model, "efforts": []}] if profile.model else []

    async def limits(self, profile: Profile) -> dict:
        return _limits("claude", [])

    async def turn(self, profile: Profile, turn: Turn) -> TurnResult:
        servers = {"oqa_studio": turn.bridge.stdio()} if turn.bridge else {}
        args = ["-p", "--output-format", "stream-json", "--include-partial-messages", "--verbose", "--strict-mcp-config",
                "--mcp-config", json.dumps({"mcpServers": servers}), "--tools", "", "--permission-prompts", "none"]
        # The MCP config can contain a short-lived bridge credential. Do not put it on the command line.
        import tempfile
        with tempfile.TemporaryDirectory(prefix="oqa-claude-", dir=turn.cwd) as directory:
            config = Path(directory) / "mcp.json"
            config.write_text(args[args.index("--mcp-config") + 1], encoding="utf-8")
            args[args.index("--mcp-config") + 1] = str(config)
            if turn.conversation_id:
                args += ["--resume", turn.conversation_id]
            if profile.model:
                args += ["--model", profile.model]
            process = await spawn(profile, args, cwd=turn.cwd)
            stderr = asyncio.create_task(drain(process.stderr))
            try:
                process.stdin.write(turn.prompt.encode("utf-8"))
                await process.stdin.drain()
                process.stdin.close()
                return await _cancel_race(self._stream(process, turn), turn, lambda: terminate(process))
            finally:
                await terminate(process)
                await asyncio.gather(stderr, return_exceptions=True)

    @staticmethod
    async def _stream(process: asyncio.subprocess.Process, turn: Turn) -> TurnResult:
        cid = None
        message_id = "claude"
        tools: dict[str, dict] = {}
        while row := await read_json_line(process.stdout):
            kind = row.get("type")
            if kind == "system" and row.get("subtype") == "init":
                cid = _bind(turn, row.get("session_id"))
            elif kind == "stream_event":
                event = row.get("event") or {}
                if event.get("type") == "message_start":
                    message_id = (event.get("message") or {}).get("id") or message_id
                delta = event.get("delta") or {}
                if delta.get("type") == "text_delta":
                    turn.emit("agent.message.delta", {"messageId": message_id, "text": delta.get("text", "")})
            elif kind in {"assistant", "user"}:
                for item in (row.get("message") or {}).get("content") or []:
                    if item.get("type") == "tool_use":
                        tools[item["id"]] = item
                        _tool(turn.emit, item, complete=False)
                    elif item.get("type") == "tool_result" and (tool := tools.pop(item.get("tool_use_id"), None)):
                        _tool(turn.emit, {**tool, "status": "failed" if item.get("is_error") else "completed"}, complete=True)
            elif kind == "rate_limit_event":
                data = row.get("rate_limit_info") or {}
                used = data.get("utilization")
                window = ([{"label": str(data.get("rateLimitType") or "quota"), "usedPercent": used * 100,
                            "resetAt": data.get("resetsAt") * 1000 if isinstance(data.get("resetsAt"), int) else None}]
                          if isinstance(used, (int, float)) else [])
                turn.emit("agent.limits.updated", _limits("claude", window))
            elif kind == "result":
                if row.get("is_error") or row.get("subtype") != "success":
                    raise AgentError("AI_TURN_FAILED", "Claude did not complete the turn")
                cid = cid or _bind(turn, row.get("session_id"))
                usage = row.get("usage") or {}
                used = sum(usage.get(k) or 0 for k in ("input_tokens", "output_tokens", "cache_creation_input_tokens", "cache_read_input_tokens"))
                turn.emit("agent.usage.updated", _usage("claude", used if usage else None))
                final = str(row.get("result") or "")
                if final:
                    turn.emit("agent.message.final", {"messageId": message_id, "text": final})
                if await process.wait() != 0:
                    raise AgentError("AI_TURN_FAILED", "Claude exited with a failure status")
                return TurnResult(cid, final)
        raise AgentError("CLI_DISCONNECTED", "Claude exited before producing a result")


ADAPTERS = {"codex": CodexAdapter(), "claude": ClaudeAdapter(), "agy": AgyAdapter()}
