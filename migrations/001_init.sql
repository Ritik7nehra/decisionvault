-- DecisionVault CockroachDB schema.
-- Each statement is separated so migrations run one DDL statement per transaction.

CREATE TABLE IF NOT EXISTS workspaces (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    name VARCHAR(120) NOT NULL,
    access_token_hash VARCHAR(64) NOT NULL,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now()
);

-- statement-break

CREATE TABLE IF NOT EXISTS conversations (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    workspace_id UUID NOT NULL REFERENCES workspaces(id) ON DELETE CASCADE,
    label VARCHAR(120) NULL,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now()
);

-- statement-break

CREATE TABLE IF NOT EXISTS messages (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    conversation_id UUID NOT NULL REFERENCES conversations(id) ON DELETE CASCADE,
    role VARCHAR(16) NOT NULL CHECK (role IN ('user', 'assistant', 'system')),
    content TEXT NOT NULL,
    metadata JSONB NOT NULL DEFAULT '{}'::JSONB,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now()
);

-- statement-break

CREATE TABLE IF NOT EXISTS memories (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    workspace_id UUID NOT NULL REFERENCES workspaces(id) ON DELETE CASCADE,
    source_message_id UUID NULL REFERENCES messages(id) ON DELETE SET NULL,
    memory_type VARCHAR(24) NOT NULL CHECK (
        memory_type IN ('decision', 'constraint', 'preference', 'fact', 'task')
    ),
    subject VARCHAR(160) NOT NULL,
    content TEXT NOT NULL,
    stance VARCHAR(16) NOT NULL DEFAULT 'neutral' CHECK (
        stance IN ('adopt', 'reject', 'neutral')
    ),
    status VARCHAR(16) NOT NULL DEFAULT 'active' CHECK (
        status IN ('active', 'superseded')
    ),
    importance INT NOT NULL DEFAULT 3 CHECK (importance BETWEEN 1 AND 5),
    confidence DECIMAL(5,4) NOT NULL DEFAULT 0.8000 CHECK (
        confidence BETWEEN 0 AND 1
    ),
    embedding VECTOR({{EMBEDDING_DIMENSION}}) NOT NULL,
    metadata JSONB NOT NULL DEFAULT '{}'::JSONB,
    superseded_by_id UUID NULL REFERENCES memories(id),
    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    VECTOR INDEX memory_embedding_idx (
        workspace_id,
        embedding vector_cosine_ops
    )
);

-- statement-break

CREATE TABLE IF NOT EXISTS agent_runs (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    conversation_id UUID NOT NULL REFERENCES conversations(id) ON DELETE CASCADE,
    input_message_id UUID NOT NULL REFERENCES messages(id) ON DELETE CASCADE,
    output_message_id UUID NULL REFERENCES messages(id) ON DELETE SET NULL,
    retrieved_memory_ids UUID[] NOT NULL DEFAULT ARRAY[]::UUID[],
    plan JSONB NOT NULL DEFAULT '{}'::JSONB,
    model_id VARCHAR(200) NOT NULL,
    embedding_model_id VARCHAR(200) NOT NULL,
    latency_ms INT8 NOT NULL DEFAULT 0,
    status VARCHAR(16) NOT NULL CHECK (status IN ('completed', 'failed')),
    error_code VARCHAR(120) NULL,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now()
);

-- statement-break

CREATE INDEX IF NOT EXISTS conversations_workspace_created_idx
ON conversations (workspace_id, created_at DESC);

-- statement-break

CREATE INDEX IF NOT EXISTS messages_conversation_created_idx
ON messages (conversation_id, created_at DESC)
STORING (role, content);

-- statement-break

CREATE INDEX IF NOT EXISTS memories_workspace_timeline_idx
ON memories (workspace_id, created_at DESC)
STORING (
    memory_type,
    subject,
    content,
    stance,
    status,
    importance,
    confidence,
    superseded_by_id,
    updated_at
);

-- statement-break

CREATE INDEX IF NOT EXISTS agent_runs_conversation_created_idx
ON agent_runs (conversation_id, created_at DESC)
STORING (status, latency_ms, model_id, retrieved_memory_ids);
