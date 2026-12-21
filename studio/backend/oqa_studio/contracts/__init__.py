from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, JsonValue, SecretStr, StringConstraints
from pydantic.alias_generators import to_camel

Name = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=160)]
Text = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1)]
SqlId = Annotated[str, StringConstraints(pattern=r"^[a-zA-Z0-9][a-zA-Z0-9_.:-]{0,127}$")]
CaseId = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=512)]
Revision = Annotated[int, Field(ge=0)]
Provider = Literal["codex", "claude", "agy"]
Phase = Literal["DRAFT", "ANALYZING", "REVIEW", "PREPARING", "RUNNING", "TRIAGE", "STOPPED", "DONE"]
JSONObject = dict[str, JsonValue]


class ContractModel(BaseModel):
    model_config = ConfigDict(alias_generator=to_camel, populate_by_name=True, extra="forbid")


class ErrorResponse(ContractModel):
    code: str
    message: str
    details: JsonValue = None
    request_id: str


class Acknowledged(ContractModel):
    ok: bool = True


class JobAccepted(ContractModel):
    job_id: str


AiPolicy = Literal["auto", "ask", "readOnly"]


class AiProfileCreate(ContractModel):
    name: Name
    provider: Provider
    executable: str | None = None
    config_scope: str | None = None
    model: str | None = None
    effort: str | None = None
    policy: AiPolicy = "ask"


class AiProfilePatch(ContractModel):
    name: Name | None = None
    executable: str | None = None
    config_scope: str | None = None
    model: str | None = None
    effort: str | None = None
    policy: AiPolicy | None = None
    enabled: bool | None = None


class AiCapabilities(ContractModel):
    resume: bool = False
    summary: bool = False
    tool_stream: bool = False
    usage: bool = False
    limits: bool = False
    mcp: bool = False
    cancel: bool = False
    plugin_discovery: bool = False
    interactive_approval: bool = False
    steering: bool = False


class AiProbe(ContractModel):
    status: Literal["not_installed", "logged_out", "logging_in", "logged_in", "error", "unknown"]
    version: str | None = None
    account: str | None = None
    checked_at: int | None = None
    skill_version: str | None = None
    capabilities: AiCapabilities = Field(default_factory=AiCapabilities)
    detail: str | None = None


class AiProfile(AiProfileCreate):
    id: SqlId
    enabled: bool = True
    probe: AiProbe | None = None
    same_credential: list[str] = Field(default_factory=list)
    same_account: list[str] = Field(default_factory=list)


class AiModel(ContractModel):
    id: str
    label: str
    efforts: list[str] = Field(default_factory=list)


class LimitWindow(ContractModel):
    label: str
    used_percent: float = Field(ge=0)
    reset_at: int | None = None


class Limits(ContractModel):
    availability: Literal["available", "unavailable"]
    windows: list[LimitWindow] = Field(default_factory=list)
    timestamp: int | None = None


class LoginAttempt(ContractModel):
    id: SqlId
    profile_id: SqlId
    status: Literal["starting", "waiting", "complete", "failed", "cancelled", "expired"]
    url: str | None = None
    device_code: str | None = None
    paste_back: bool = False
    expires_at: int | None = None
    detail: str | None = None


class LoginComplete(ContractModel):
    code: SecretStr


class WorkbookRevision(ContractModel):
    id: SqlId
    revision: Revision
    artifact_id: SqlId
    file_hash: str
    filename: str
    created_at: int


class CaseSource(ContractModel):
    sheet: str
    range: str


class Oracle(BaseModel):
    """OQA contract: native field names are retained instead of camel-casing."""

    model_config = ConfigDict(extra="forbid")
    source: Literal["testcase", "bd"]
    ref: Text
    quote: Text


class OqaStep(BaseModel):
    model_config = ConfigDict(extra="allow")
    n: int = Field(ge=1)
    action: Text
    expected: Text
    oracle: Oracle


class OqaQuestion(BaseModel):
    model_config = ConfigDict(extra="forbid")
    question: Text
    source: Literal["testcase", "bd", "gap"]
    ref: Text
    quote: Text


class OqaSetup(BaseModel):
    model_config = ConfigDict(extra="forbid")
    what: Text
    model: Text
    op: Text
    via: Literal["rpc", "ui"]
    why: str = ""


class OqaAnalysis(BaseModel):
    model_config = ConfigDict(extra="allow")
    id: CaseId
    verdict: Literal["ready", "needs_info", "skip"]
    profile: Name
    lang: Name
    screens: list[str]
    steps: list[OqaStep]
    under_test: list[tuple[str, str]] = Field(default_factory=list)
    setup: list[OqaSetup] = Field(default_factory=list)
    questions: list[OqaQuestion] = Field(default_factory=list)
    conflicts: list[JSONObject] = Field(default_factory=list)
    decisions: JSONObject | list[JSONObject] | None = None


class TemplateBinding(ContractModel):
    key: SqlId
    revision: int = Field(gt=0)
    bindings: JSONObject = Field(default_factory=dict)


class CaseCreate(ContractModel):
    case_id: CaseId
    title: Name
    precondition: str = ""
    steps: str = ""
    expected: str = ""
    role: str = ""
    data: str = ""
    selected: bool = True
    source: CaseSource | None = None


class CasePatch(ContractModel):
    base_revision: Revision
    title: Name | None = None
    precondition: str | None = None
    steps: str | None = None
    expected: str | None = None
    role: str | None = None
    data: str | None = None
    selected: bool | None = None
    analysis: OqaAnalysis | None = None
    templates: list[TemplateBinding] | None = None
    runner: Literal["python", "hybrid"] | None = None
    hybrid_recipe: JSONObject | None = None


class CaseAdd(CaseCreate):
    base_revision: Revision


class CaseView(CaseCreate):
    revision: Revision
    analysis: OqaAnalysis | None = None
    templates: list[TemplateBinding] = Field(default_factory=list)
    runner: Literal["python", "hybrid"] | None = None
    hybrid_recipe: JSONObject | None = None
    status: str | None = None
    verdict: str | None = None
    result: JSONObject | None = None


class AnalysisCase(ContractModel):
    title: Name
    source: CaseSource | None = None
    analysis: OqaAnalysis
    templates: list[TemplateBinding] = Field(default_factory=list)


class AnalysisEnvelope(ContractModel):
    schema_version: Literal[1] = 1
    session_id: SqlId
    base_revision: Revision
    workbook_revision_id: SqlId
    operation: Literal["initial_analysis", "reread", "chat_patch"]
    cases: list[AnalysisCase] = Field(default_factory=list)
    patches: list[JSONObject] = Field(default_factory=list)


class SessionCreate(ContractModel):
    workspace_ref: Name
    odoo_env: Name = "main"
    odoo_profile: Name
    ai_profile_id: SqlId
    ai_model: str | None = None
    ai_effort: str | None = None


class SessionSummary(SessionCreate):
    id: SqlId
    phase: Phase
    revision: Revision
    oqa_session_id: str | None = None
    provider_conversation_id: str | None = None
    workbook: WorkbookRevision | None = None
    blocked_reason: str | None = None
    updated_at: int


class ChatMessage(ContractModel):
    id: SqlId
    role: Literal["user", "assistant", "system"]
    content: str
    created_at: int
    turn_id: SqlId | None = None


class ProposalView(ContractModel):
    id: SqlId
    base_revision: Revision
    status: Literal["ready", "stale", "applied", "discarded"]
    operation: Literal["initial_analysis", "reread", "chat_patch"]
    summary: str
    changes: list[JSONObject] = Field(default_factory=list)
    created_at: int


class SessionDetail(SessionSummary):
    cases: list[CaseView] = Field(default_factory=list)
    chat: list[ChatMessage] = Field(default_factory=list)
    event_cursor: int = 0
    snapshot_hash: str | None = None
    oqa_strategy_hash: str | None = None
    proposals: list[ProposalView] = Field(default_factory=list)
    blockers: list[JSONObject] = Field(default_factory=list)
    env_gate: JSONObject | None = None
    pending_triage: list[JSONObject] = Field(default_factory=list)
    pending_reviews: list[JSONObject] = Field(default_factory=list)
    pending_permissions: list[JSONObject] = Field(default_factory=list)
    ai_busy: bool = False
    usage: JSONObject | None = None
    counts: dict[str, int] = Field(default_factory=dict)


class RevisionRequest(ContractModel):
    base_revision: Revision


class AnalyzeRequest(RevisionRequest):
    case_ids: list[CaseId] | None = None


class ChatRequest(RevisionRequest):
    message: Text


class RereadRequest(AnalyzeRequest):
    workbook_revision_id: SqlId | None = None
    instructions: str | None = None


class ApproveRequest(RevisionRequest):
    snapshot_hash: Text
    oqa_strategy_hash: Text


class RerunRequest(ContractModel):
    case_ids: list[CaseId] = Field(default_factory=list)
    failed_only: bool = False
    regression_attempt_id: SqlId | None = None


class DecisionRequest(ContractModel):
    decision: Literal["accept", "decline", "cancel"]


class WaiverRequest(ContractModel):
    requirement: Name
    reason: Text


class TriageRequest(ContractModel):
    classification: Literal["product", "script", "env", "bd"]
    note: Text
    bd_ref: str | None = None


class ReviewPassRequest(ContractModel):
    action: Literal["APPROVE", "REJECT"]
    reason: str = ""


class WorkspaceEnv(ContractModel):
    url: str
    db: str = ""


class WorkspacePatch(ContractModel):
    envs: dict[str, WorkspaceEnv] | None = None
    workers: int | None = Field(default=None, ge=1, le=16)


class WorkspaceProfilePatch(ContractModel):
    login: Name | None = None
    language: str | None = None
    passwords: dict[str, SecretStr] = Field(default_factory=dict)


class WorkspaceProfileCreate(WorkspaceProfilePatch):
    name: SqlId
    login: Name


class WorkspaceProfile(ContractModel):
    name: SqlId
    login: str
    language: str | None = None
    credential_envs: list[str] = Field(default_factory=list)


class WorkspaceView(ContractModel):
    id: SqlId
    envs: dict[str, WorkspaceEnv]
    profiles: list[WorkspaceProfile]
    workers: int | None = None


class WorkspaceCheck(ContractModel):
    env: str
    profile: str
    ok: bool
    detail: str


class PreflightItem(ContractModel):
    id: str
    label: str
    ok: bool
    required: bool = True
    detail: str


class SitemapRefresh(ContractModel):
    profile: Name = "admin"
    env: Name = "main"


class SitemapView(ContractModel):
    profile: str
    version: str | None = None
    actions: list[JSONObject] = Field(default_factory=list)
    catalog: JSONObject = Field(default_factory=dict)
    diff: dict[str, list[str]] | None = None


class ScreenRuleCreate(ContractModel):
    screen_ref: Text
    text: Text
    source_refs: list[str] = Field(default_factory=list)


class ScreenRulePatch(ContractModel):
    base_revision: Revision
    text: Text
    source_refs: list[str] = Field(default_factory=list)


class ScreenRule(ScreenRuleCreate):
    id: SqlId
    rule_key: SqlId
    revision: Revision
    workspace_ref: Name
    status: str


class KnowledgeCreate(ContractModel):
    text: Text
    model: str = ""
    screen: str = ""
    scope: str = "workspace"


class KnowledgePatch(ContractModel):
    text: Text | None = None
    model: str | None = None
    screen: str | None = None
    scope: str | None = None
    status: Literal["pending", "approved", "rejected"] | None = None


class KnowledgeEntry(KnowledgeCreate):
    id: str | int
    status: str


class RecordingStart(ContractModel):
    workspace_ref: Name
    odoo_env: Name = "main"
    odoo_profile: Name
    screen_ref: str | None = None
    session_id: SqlId | None = None
    ai_profile_id: SqlId | None = None


class Recording(RecordingStart):
    id: SqlId
    status: str
    artifact_id: SqlId | None = None


class RecordingDraft(ContractModel):
    command_key: SqlId
    instructions: str | None = None


class CommandCompatibility(ContractModel):
    workspace_refs: list[str] = Field(default_factory=list)
    odoo_major_versions: list[int] = Field(default_factory=list)
    editions: list[str] = Field(default_factory=list)
    modules: list[str] = Field(default_factory=list)
    screen_refs: list[str] = Field(default_factory=list)


class NewCommandRevision(ContractModel):
    scope_key: SqlId
    source: Text
    compatibility: CommandCompatibility
    parameters: JSONObject = Field(default_factory=dict)
    source_refs: list[str] = Field(default_factory=list)
    recording_id: SqlId | None = None


class CommandCreate(NewCommandRevision):
    command_key: SqlId


class CommandView(ContractModel):
    scope_key: SqlId
    command_key: SqlId
    revision: int = Field(gt=0)
    status: Literal["draft", "published", "retired"]
    compatibility: CommandCompatibility
    parameters: JSONObject = Field(default_factory=dict)
    artifact_id: SqlId | None = None


class CommandTest(ContractModel):
    workspace_ref: Name
    odoo_env: Name = "main"
    odoo_profile: Name
    bindings: JSONObject = Field(default_factory=dict)
