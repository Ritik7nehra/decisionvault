-- Department orchestration: member keys, plans, tasks, approvals, tool calls and an audit trail.
-- Everything here only adds tables, so the previous version of the service keeps working.

CREATE TABLE IF NOT EXISTS workspace_members (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    workspace_id UUID NOT NULL REFERENCES workspaces(id) ON DELETE CASCADE,
    name VARCHAR(80) NOT NULL,
    role VARCHAR(16) NOT NULL CHECK (role IN ('operator', 'approver', 'viewer')),
    key_hash VARCHAR(64) NOT NULL,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    revoked_at TIMESTAMPTZ NULL,
    UNIQUE INDEX workspace_members_key_idx (workspace_id, key_hash)
);

-- statement-break

CREATE TABLE IF NOT EXISTS orchestration_runs (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    workspace_id UUID NOT NULL REFERENCES workspaces(id) ON DELETE CASCADE,
    goal TEXT NOT NULL,
    status VARCHAR(16) NOT NULL CHECK (status IN (
        'planned', 'running', 'waiting', 'paused', 'completed', 'partial', 'failed', 'cancelled'
    )),
    planner VARCHAR(200) NOT NULL,
    plan_version INT NOT NULL DEFAULT 1,
    notes JSONB NOT NULL DEFAULT '{}'::JSONB,
    request_key VARCHAR(64) NULL,
    input_tokens INT8 NOT NULL DEFAULT 0,
    output_tokens INT8 NOT NULL DEFAULT 0,
    embedding_tokens INT8 NOT NULL DEFAULT 0,
    planning_ms INT8 NOT NULL DEFAULT 0,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    UNIQUE INDEX orchestration_runs_request_idx (workspace_id, request_key),
    INDEX orchestration_runs_timeline_idx (workspace_id, created_at DESC)
);

-- statement-break

CREATE TABLE IF NOT EXISTS orchestration_tasks (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    run_id UUID NOT NULL REFERENCES orchestration_runs(id) ON DELETE CASCADE,
    plan_version INT NOT NULL,
    position INT NOT NULL,
    step VARCHAR(8) NOT NULL,
    title VARCHAR(200) NOT NULL,
    role VARCHAR(24) NOT NULL,
    tool VARCHAR(48) NOT NULL,
    arguments JSONB NOT NULL,
    depends_on STRING[] NOT NULL DEFAULT ARRAY[]::STRING[],
    status VARCHAR(20) NOT NULL CHECK (status IN (
        'pending', 'awaiting_approval', 'approved', 'running', 'handed_off',
        'succeeded', 'failed', 'rejected', 'blocked', 'skipped', 'cancelled'
    )),
    needs_approval BOOL NOT NULL,
    routing_reason VARCHAR(400) NOT NULL,
    action_hash VARCHAR(64) NOT NULL,
    result JSONB NULL,
    error VARCHAR(300) NULL,
    attempts INT NOT NULL DEFAULT 0,
    updated_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    UNIQUE INDEX orchestration_tasks_step_idx (run_id, step)
);

-- statement-break

CREATE TABLE IF NOT EXISTS orchestration_approvals (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    task_id UUID NOT NULL REFERENCES orchestration_tasks(id) ON DELETE CASCADE,
    action_hash VARCHAR(64) NOT NULL,
    decision VARCHAR(10) NOT NULL CHECK (decision IN ('approved', 'rejected')),
    decided_by UUID NOT NULL REFERENCES workspace_members(id) ON DELETE CASCADE,
    reason VARCHAR(500) NOT NULL DEFAULT '',
    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    used_at TIMESTAMPTZ NULL,
    INDEX orchestration_approvals_task_idx (task_id)
);

-- statement-break

-- One row per distinct action in a run. It is what stops finished work being done twice.
CREATE TABLE IF NOT EXISTS tool_calls (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    workspace_id UUID NOT NULL REFERENCES workspaces(id) ON DELETE CASCADE,
    run_id UUID NOT NULL REFERENCES orchestration_runs(id) ON DELETE CASCADE,
    task_id UUID NOT NULL REFERENCES orchestration_tasks(id) ON DELETE CASCADE,
    idempotency_key VARCHAR(64) NOT NULL,
    tool VARCHAR(48) NOT NULL,
    status VARCHAR(12) NOT NULL CHECK (status IN ('started', 'succeeded', 'failed')),
    result JSONB NULL,
    latency_ms INT8 NULL,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    UNIQUE INDEX tool_calls_key_idx (workspace_id, idempotency_key)
);

-- statement-break

-- The application only inserts and reads here. See ops/least_privilege.sql.
CREATE TABLE IF NOT EXISTS audit_events (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    workspace_id UUID NOT NULL REFERENCES workspaces(id) ON DELETE CASCADE,
    run_id UUID NULL,
    step VARCHAR(8) NULL,
    actor VARCHAR(120) NOT NULL,
    event VARCHAR(48) NOT NULL,
    details JSONB NOT NULL DEFAULT '{}'::JSONB,
    created_at TIMESTAMPTZ NOT NULL DEFAULT clock_timestamp(),
    INDEX audit_events_run_idx (run_id, created_at),
    INDEX audit_events_workspace_idx (workspace_id, created_at DESC),
    INDEX audit_events_kind_idx (event, created_at DESC) STORING (workspace_id)
);
