from typing import Annotated, Literal

from pydantic import Field

from .schemas import CaseId, ContractModel, JSONObject, LimitWindow, Phase, SqlId


class EventBase(ContractModel):
    id: int = Field(gt=0)
    occurred_at: int
    source: Literal["agent", "oqa", "studio"]
    job_id: SqlId | None = None
    turn_id: SqlId | None = None
    case_id: CaseId | None = None
    attempt_id: SqlId | None = None


class MessagePayload(ContractModel):
    message_id: str
    text: str


class MessageEvent(EventBase):
    kind: Literal["agent.message.delta", "agent.message.final"]
    payload: MessagePayload


class SummaryPayload(ContractModel):
    item_id: str
    text: str


class SummaryEvent(EventBase):
    kind: Literal["agent.summary.delta"]
    payload: SummaryPayload


class PlanStep(ContractModel):
    text: str
    status: Literal["pending", "running", "completed"]


class PlanPayload(ContractModel):
    steps: list[PlanStep]


class PlanEvent(EventBase):
    kind: Literal["agent.plan.updated"]
    payload: PlanPayload


class ToolPayload(ContractModel):
    tool_call_id: str
    name: str
    status: str
    summary: str | None = None


class ToolEvent(EventBase):
    kind: Literal["agent.tool.started", "agent.tool.completed"]
    payload: ToolPayload


class PermissionPayload(ContractModel):
    request_id: str
    name: str
    status: str
    expires_at: int | None = None


class PermissionEvent(EventBase):
    kind: Literal["agent.permission.requested", "agent.permission.resolved"]
    payload: PermissionPayload


class UsagePayload(ContractModel):
    availability: Literal["available", "unavailable"]
    turn_tokens: int | None = Field(default=None, ge=0)
    session_tokens: int | None = Field(default=None, ge=0)
    context_used: int | None = Field(default=None, ge=0)
    context_window: int | None = Field(default=None, ge=0)
    timestamp: int
    provider: str


class UsageEvent(EventBase):
    kind: Literal["agent.usage.updated"]
    payload: UsagePayload


class LimitsPayload(ContractModel):
    availability: Literal["available", "unavailable"]
    windows: list[LimitWindow] = Field(default_factory=list)
    timestamp: int
    provider: str


class LimitsEvent(EventBase):
    kind: Literal["agent.limits.updated"]
    payload: LimitsPayload


class PhasePayload(ContractModel):
    phase: Phase
    oqa_phase: str | None = None
    reason: str | None = None


class PhaseEvent(EventBase):
    kind: Literal["oqa.phase.changed"]
    payload: PhasePayload


class CasePayload(ContractModel):
    case_id: str
    status: str
    verdict: str | None = None
    effects: dict[str, int | Literal["unknown"]] | None = None
    unexecuted: list[str] | None = None
    reason: str | None = None
    artifact_ids: list[str] = Field(default_factory=list)


class CaseEvent(EventBase):
    kind: Literal["oqa.case.updated"]
    payload: CasePayload


class StepPayload(CasePayload):
    step: int = Field(ge=1)
    title: str | None = None


class StepEvent(EventBase):
    kind: Literal["oqa.step.started", "oqa.step.finished"]
    payload: StepPayload


class ProposalPayload(ContractModel):
    proposal_id: str
    revision: int = Field(ge=0)


class ProposalEvent(EventBase):
    kind: Literal["session.proposal.ready", "session.proposal.stale"]
    payload: ProposalPayload


class GatePayload(ContractModel):
    conditions: list[JSONObject]


class GateEvent(EventBase):
    kind: Literal["session.gate.updated"]
    payload: GatePayload


class HybridRecipePayload(ContractModel):
    case_id: CaseId
    revision: int = Field(ge=0)


class HybridRecipeEvent(EventBase):
    kind: Literal["session.hybrid.recipe"]
    payload: HybridRecipePayload


class HybridCommandPayload(ContractModel):
    case_id: CaseId
    native_attempt: str
    revision: int
    cursor: int
    status: str
    event: str
    command: JSONObject | None = None
    result: JSONObject | None = None
    detail: JSONObject = Field(default_factory=dict)
    reason: str | None = None
    artifact_id: str | None = None


class HybridCommandEvent(EventBase):
    kind: Literal["oqa.hybrid.command"]
    payload: HybridCommandPayload


SessionEvent = Annotated[
    MessageEvent | SummaryEvent | PlanEvent | ToolEvent | PermissionEvent | UsageEvent | LimitsEvent
    | PhaseEvent | CaseEvent | StepEvent | ProposalEvent | GateEvent | HybridRecipeEvent | HybridCommandEvent,
    Field(discriminator="kind"),
]
