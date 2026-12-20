import asyncio
from collections.abc import AsyncIterator
import json
import re

from pydantic import TypeAdapter

from ..api.events import SessionEvent
from ..persistence.repositories import Repositories, utc_ms


EVENT_SOA = TypeAdapter(SessionEvent)
_SECRET = re.compile(r"(?i)(\b(?:token|password|api[_ -]?key|authorization)\b[\"']?\s*[:=]\s*|\bBearer\s+)[^\s,;\"']+")


def visible_text(text: str) -> str:
    return _SECRET.sub(r"\1[redacted]", text)[:32_000]


def visible_payload(value):
    if isinstance(value, dict):
        return {key: visible_payload(item) for key, item in value.items()}
    if isinstance(value, list):
        return [visible_payload(item) for item in value]
    return visible_text(value) if isinstance(value, str) else value


class SessionEvents:
    def __init__(self, repos: Repositories):
        self.repos = repos

    def publish(self, session_id: str, kind: str, payload: dict, *, source: str = "studio", **ids) -> dict:
        display = visible_payload(payload)
        occurred_at = utc_ms()
        public_ids = {key: value for key, value in ids.items() if key != "source_event_id"}
        validated = EVENT_SOA.validate_python({"id": 1, "kind": kind, "source": source,
                                              "occurredAt": occurred_at, "payload": display, **public_ids})
        record = self.repos.events.append(session_id, kind, source, validated.payload.model_dump(mode="json", by_alias=True),
                                          occurred_at=occurred_at, **ids)
        return self.public(record)

    @staticmethod
    def public(record: dict) -> dict:
        return {"id": record["seq"], "kind": record["kind"], "source": record["source"],
                "occurredAt": record["occurred_at"], "jobId": record["job_id"], "turnId": record["turn_id"],
                "caseId": record["case_id"], "attemptId": record["attempt_id"], "payload": record["payload"]}

    def replay(self, session_id: str, cursor: int = 0) -> list[dict]:
        return [self.public(item) for item in self.repos.events.after(session_id, cursor)]

    async def stream(self, session_id: str, cursor: int = 0, *, heartbeat: int = 15,
                     poll: float = 0.25) -> AsyncIterator[str]:
        idle = 0.0
        while True:
            events = await asyncio.to_thread(self.replay, session_id, cursor)
            if events:
                idle = 0.0
                for event in events:
                    cursor = event["id"]
                    yield f"id: {cursor}\ndata: {json.dumps(event, ensure_ascii=False)}\n\n"
            else:
                if idle >= heartbeat:
                    yield ": heartbeat\n\n"
                    idle = 0.0
                await asyncio.sleep(poll)
                idle += poll
