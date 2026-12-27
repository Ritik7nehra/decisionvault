-- CockroachDB accelerates a filtered vector search only when the filtered columns are
-- index prefixes. Retrieval filters on workspace_id and status, so both lead the index.

-- Required to add a vector index to a table that already has rows.
SET sql_safe_updates = false;

-- statement-break

CREATE VECTOR INDEX IF NOT EXISTS memory_active_embedding_idx
ON memories (workspace_id, status, embedding vector_cosine_ops);

-- statement-break

DROP INDEX IF EXISTS memories@memory_embedding_idx;

-- statement-break

-- Supports the chat usage caps.
CREATE INDEX IF NOT EXISTS messages_role_created_idx
ON messages (role, created_at DESC)
STORING (conversation_id);
