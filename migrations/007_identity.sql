-- Key expiry, sign-in with an identity provider, and data classes on decisions.
-- Only adds columns and tables, so the previous version of the service keeps working.

-- Every key expires, even one created by code that does not say when.
ALTER TABLE workspace_members
    ADD COLUMN IF NOT EXISTS expires_at TIMESTAMPTZ NOT NULL DEFAULT (now() + INTERVAL '90 days');

-- statement-break

-- Set only for people who sign in. identity_subject is the provider's ID, fixed at first use.
ALTER TABLE workspace_members
    ADD COLUMN IF NOT EXISTS email VARCHAR(254) NULL,
    ADD COLUMN IF NOT EXISTS identity_subject VARCHAR(255) NULL;

-- statement-break

CREATE TABLE IF NOT EXISTS member_sessions (
    key_hash VARCHAR(64) PRIMARY KEY,
    workspace_id UUID NOT NULL REFERENCES workspaces(id) ON DELETE CASCADE,
    member_id UUID NOT NULL REFERENCES workspace_members(id) ON DELETE CASCADE,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    expires_at TIMESTAMPTZ NOT NULL,
    INDEX member_sessions_expiry_idx (expires_at)
);

-- statement-break

-- One row per sign-in attempt. It holds the PKCE verifier until the provider sends the
-- browser back, then a one-time code the page swaps for a session.
CREATE TABLE IF NOT EXISTS sign_in_requests (
    state_hash VARCHAR(64) PRIMARY KEY,
    workspace_id UUID NOT NULL REFERENCES workspaces(id) ON DELETE CASCADE,
    code_verifier VARCHAR(128) NOT NULL,
    nonce VARCHAR(64) NOT NULL,
    expires_at TIMESTAMPTZ NOT NULL,
    used_at TIMESTAMPTZ NULL,
    handoff_hash VARCHAR(64) NULL,
    member_id UUID NULL REFERENCES workspace_members(id) ON DELETE CASCADE,
    INDEX sign_in_requests_workspace_idx (workspace_id, expires_at),
    UNIQUE INDEX sign_in_requests_handoff_idx (handoff_hash)
);

-- statement-break

ALTER TABLE memories
    ADD COLUMN IF NOT EXISTS data_class VARCHAR(16) NOT NULL DEFAULT 'internal';

-- statement-break

ALTER TABLE memories ADD CONSTRAINT IF NOT EXISTS memories_data_class_check
CHECK (data_class IN ('public', 'internal', 'confidential', 'restricted'));
