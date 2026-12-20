CREATE TABLE ai_profile (
    id TEXT PRIMARY KEY,
    name TEXT NOT NULL,
    provider TEXT NOT NULL CHECK (provider IN ('codex', 'claude', 'agy')),
    executable TEXT,
    config_scope TEXT,
    model TEXT,
    effort TEXT,
    policy TEXT NOT NULL DEFAULT 'ask',
    enabled INTEGER NOT NULL DEFAULT 1 CHECK (enabled IN (0, 1)),
    created_at INTEGER NOT NULL,
    updated_at INTEGER NOT NULL
);

CREATE TABLE test_session (
    id TEXT PRIMARY KEY,
    workspace_ref TEXT NOT NULL,
    odoo_env TEXT NOT NULL,
    odoo_profile TEXT NOT NULL,
    ai_profile_id TEXT NOT NULL REFERENCES ai_profile(id),
    ai_model TEXT,
    ai_effort TEXT,
    oqa_session_id TEXT,
    provider_conversation_id TEXT,
    phase TEXT NOT NULL DEFAULT 'DRAFT' CHECK (phase IN (
        'DRAFT', 'ANALYZING', 'REVIEW', 'PREPARING', 'RUNNING', 'TRIAGE', 'STOPPED', 'DONE'
    )),
    revision INTEGER NOT NULL DEFAULT 0 CHECK (revision >= 0),
    blocked_reason TEXT,
    created_at INTEGER NOT NULL,
    updated_at INTEGER NOT NULL
);
CREATE UNIQUE INDEX uq_session_oqa ON test_session(oqa_session_id) WHERE oqa_session_id IS NOT NULL;
CREATE UNIQUE INDEX uq_agent_conversation ON test_session(ai_profile_id, provider_conversation_id)
    WHERE provider_conversation_id IS NOT NULL;

CREATE TABLE workbook_revision (
    id TEXT PRIMARY KEY,
    session_id TEXT NOT NULL REFERENCES test_session(id),
    revision INTEGER NOT NULL CHECK (revision > 0),
    artifact_id TEXT NOT NULL,
    file_hash TEXT NOT NULL,
    filename TEXT NOT NULL,
    manifest JSON NOT NULL DEFAULT '{}' CHECK (json_valid(manifest)),
    created_at INTEGER NOT NULL,
    UNIQUE (session_id, revision), UNIQUE (session_id, id)
);

CREATE TABLE case_draft (
    id TEXT PRIMARY KEY,
    session_id TEXT NOT NULL REFERENCES test_session(id),
    revision INTEGER NOT NULL CHECK (revision >= 0),
    case_id TEXT NOT NULL,
    source JSON NOT NULL DEFAULT '{}' CHECK (json_valid(source)),
    payload JSON NOT NULL CHECK (json_valid(payload)),
    selected INTEGER NOT NULL DEFAULT 1 CHECK (selected IN (0, 1)),
    deleted INTEGER NOT NULL DEFAULT 0 CHECK (deleted IN (0, 1)),
    created_at INTEGER NOT NULL
);
CREATE UNIQUE INDEX uq_case_revision ON case_draft(session_id, revision, case_id);

CREATE TABLE analysis_proposal (
    id TEXT PRIMARY KEY,
    session_id TEXT NOT NULL REFERENCES test_session(id),
    workbook_revision_id TEXT,
    base_revision INTEGER NOT NULL CHECK (base_revision >= 0),
    status TEXT NOT NULL DEFAULT 'ready' CHECK (status IN ('ready', 'stale', 'applied', 'discarded')),
    changes JSON NOT NULL CHECK (json_valid(changes)),
    provenance JSON NOT NULL DEFAULT '{}' CHECK (json_valid(provenance)),
    created_at INTEGER NOT NULL,
    FOREIGN KEY (session_id, workbook_revision_id) REFERENCES workbook_revision(session_id, id)
);

CREATE TABLE approval_snapshot (
    id TEXT PRIMARY KEY,
    session_id TEXT NOT NULL REFERENCES test_session(id),
    workbook_revision_id TEXT NOT NULL,
    revision INTEGER NOT NULL CHECK (revision >= 0),
    snapshot_hash TEXT NOT NULL,
    oqa_strategy_hash TEXT NOT NULL,
    approved_by TEXT NOT NULL,
    snapshot JSON NOT NULL CHECK (json_valid(snapshot)),
    status TEXT NOT NULL DEFAULT 'pending' CHECK (status IN ('pending', 'confirmed', 'stale')),
    created_at INTEGER NOT NULL,
    UNIQUE (session_id, snapshot_hash), UNIQUE (session_id, id),
    FOREIGN KEY (session_id, workbook_revision_id) REFERENCES workbook_revision(session_id, id)
);

CREATE TABLE job (
    id TEXT PRIMARY KEY,
    session_id TEXT NOT NULL REFERENCES test_session(id),
    kind TEXT NOT NULL,
    idempotency_key TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'queued' CHECK (status IN ('queued', 'running', 'succeeded', 'failed', 'cancelled')),
    lease_owner TEXT,
    lease_until INTEGER,
    payload JSON NOT NULL DEFAULT '{}' CHECK (json_valid(payload)),
    result JSON CHECK (result IS NULL OR json_valid(result)),
    created_at INTEGER NOT NULL,
    updated_at INTEGER NOT NULL,
    UNIQUE (session_id, id)
);
CREATE UNIQUE INDEX uq_job_key ON job(session_id, idempotency_key);
CREATE UNIQUE INDEX uq_running_job ON job(session_id) WHERE status = 'running';
CREATE INDEX ix_job_status ON job(status, created_at);

CREATE TABLE agent_turn (
    id TEXT PRIMARY KEY,
    session_id TEXT NOT NULL REFERENCES test_session(id),
    job_id TEXT,
    provider_turn_id TEXT,
    stage TEXT NOT NULL,
    status TEXT NOT NULL,
    created_at INTEGER NOT NULL,
    finished_at INTEGER,
    UNIQUE (session_id, id),
    FOREIGN KEY (session_id, job_id) REFERENCES job(session_id, id)
);

CREATE TABLE run_attempt (
    id TEXT PRIMARY KEY,
    session_id TEXT NOT NULL REFERENCES test_session(id),
    approval_id TEXT NOT NULL,
    job_id TEXT,
    oqa_attempt_ref TEXT,
    status TEXT NOT NULL,
    case_ids JSON NOT NULL CHECK (json_valid(case_ids)),
    created_at INTEGER NOT NULL,
    finished_at INTEGER,
    UNIQUE (session_id, id),
    FOREIGN KEY (session_id, approval_id) REFERENCES approval_snapshot(session_id, id),
    FOREIGN KEY (session_id, job_id) REFERENCES job(session_id, id)
);

CREATE TABLE session_event (
    id TEXT PRIMARY KEY,
    session_id TEXT NOT NULL REFERENCES test_session(id),
    seq INTEGER NOT NULL CHECK (seq > 0),
    kind TEXT NOT NULL,
    source TEXT NOT NULL,
    source_event_id TEXT,
    job_id TEXT,
    turn_id TEXT,
    case_id TEXT,
    attempt_id TEXT,
    payload JSON NOT NULL CHECK (json_valid(payload)),
    occurred_at INTEGER NOT NULL,
    FOREIGN KEY (session_id, job_id) REFERENCES job(session_id, id),
    FOREIGN KEY (session_id, turn_id) REFERENCES agent_turn(session_id, id),
    FOREIGN KEY (session_id, attempt_id) REFERENCES run_attempt(session_id, id)
);
CREATE UNIQUE INDEX uq_session_cursor ON session_event(session_id, seq);
CREATE UNIQUE INDEX uq_source_event ON session_event(session_id, source, source_event_id)
    WHERE source_event_id IS NOT NULL;

CREATE TABLE screen_rule (
    id TEXT PRIMARY KEY,
    workspace_ref TEXT NOT NULL,
    screen_ref TEXT NOT NULL,
    rule_key TEXT NOT NULL,
    revision INTEGER NOT NULL CHECK (revision > 0),
    authored_by TEXT NOT NULL,
    status TEXT NOT NULL,
    payload JSON NOT NULL CHECK (json_valid(payload)),
    source_refs JSON NOT NULL DEFAULT '[]' CHECK (json_valid(source_refs)),
    created_at INTEGER NOT NULL,
    UNIQUE (workspace_ref, screen_ref, rule_key, revision)
);

CREATE TABLE recording (
    id TEXT PRIMARY KEY,
    session_id TEXT REFERENCES test_session(id),
    workspace_ref TEXT NOT NULL,
    screen_ref TEXT,
    odoo_env TEXT NOT NULL,
    odoo_profile TEXT NOT NULL,
    ai_profile_id TEXT REFERENCES ai_profile(id),
    authored_by TEXT NOT NULL,
    status TEXT NOT NULL,
    artifact_id TEXT,
    created_at INTEGER NOT NULL,
    stopped_at INTEGER
);

CREATE TABLE command_revision (
    id TEXT PRIMARY KEY,
    scope_key TEXT NOT NULL,
    command_key TEXT NOT NULL,
    revision INTEGER NOT NULL CHECK (revision > 0),
    authored_by TEXT NOT NULL,
    status TEXT NOT NULL CHECK (status IN ('draft', 'published', 'retired')),
    recording_id TEXT REFERENCES recording(id),
    compatibility JSON NOT NULL CHECK (json_valid(compatibility)),
    parameters JSON NOT NULL CHECK (json_valid(parameters)),
    source_refs JSON NOT NULL DEFAULT '[]' CHECK (json_valid(source_refs)),
    artifact_id TEXT,
    created_at INTEGER NOT NULL,
    published_at INTEGER
);
CREATE UNIQUE INDEX uq_command_revision ON command_revision(scope_key, command_key, revision);

CREATE TABLE chat_message (
    id TEXT PRIMARY KEY,
    session_id TEXT NOT NULL REFERENCES test_session(id),
    turn_id TEXT,
    role TEXT NOT NULL CHECK (role IN ('user', 'assistant', 'system')),
    content TEXT NOT NULL,
    created_at INTEGER NOT NULL,
    FOREIGN KEY (session_id, turn_id) REFERENCES agent_turn(session_id, id)
);
CREATE INDEX ix_chat_session ON chat_message(session_id, created_at);

CREATE TABLE agent_usage_snapshot (
    id TEXT PRIMARY KEY,
    ai_profile_id TEXT NOT NULL REFERENCES ai_profile(id),
    session_id TEXT REFERENCES test_session(id),
    turn_id TEXT,
    kind TEXT NOT NULL CHECK (kind IN ('usage', 'limits')),
    payload JSON NOT NULL CHECK (json_valid(payload)),
    occurred_at INTEGER NOT NULL,
    CHECK (turn_id IS NULL OR session_id IS NOT NULL),
    FOREIGN KEY (session_id, turn_id) REFERENCES agent_turn(session_id, id)
);

CREATE TABLE permission_request (
    id TEXT PRIMARY KEY,
    session_id TEXT NOT NULL REFERENCES test_session(id),
    turn_id TEXT NOT NULL,
    provider_request_id TEXT NOT NULL,
    payload JSON NOT NULL CHECK (json_valid(payload)),
    decision TEXT,
    expires_at INTEGER NOT NULL,
    decided_at INTEGER,
    created_at INTEGER NOT NULL,
    UNIQUE (session_id, turn_id, provider_request_id),
    FOREIGN KEY (session_id, turn_id) REFERENCES agent_turn(session_id, id)
);
