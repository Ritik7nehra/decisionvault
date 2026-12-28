-- Word search beside vector search. The column fills itself from subject and content, so code
-- that knows nothing about it (an older release during a rollback) keeps working.

ALTER TABLE memories ADD COLUMN IF NOT EXISTS search_terms TSVECTOR
AS (to_tsvector('english', subject || ' ' || content)) STORED;

-- statement-break

CREATE INVERTED INDEX IF NOT EXISTS memories_search_terms_idx
ON memories (workspace_id, search_terms);
