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
    agent_runs
TO decisionvault_app;

-- The application never deletes records during normal operation.
-- Keep DELETE ungranted for a smaller blast radius.
