-- Replace decisionvault_app and the password before running.
-- Run these statements as a CockroachDB administrator.

CREATE USER decisionvault_app WITH PASSWORD 'REPLACE_WITH_A_STRONG_PASSWORD';

GRANT CONNECT ON DATABASE defaultdb TO decisionvault_app;
GRANT USAGE ON SCHEMA public TO decisionvault_app;
GRANT SELECT, INSERT, UPDATE ON TABLE
    workspaces,
    conversations,
    messages,
    memories,
    agent_runs,
    workspace_members,
    orchestration_runs,
    orchestration_tasks,
    orchestration_approvals,
    tool_calls,
    member_sessions,
    sign_in_requests
TO decisionvault_app;

-- The audit trail can be added to and read, never changed.
GRANT SELECT, INSERT ON TABLE audit_events TO decisionvault_app;

-- The application never deletes records during normal operation.
-- Keep DELETE ungranted for a smaller blast radius. scripts/purge_retention.py and
-- scripts/reset_approvers.py are run by an operator with a different user.
