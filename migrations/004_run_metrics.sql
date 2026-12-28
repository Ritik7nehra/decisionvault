-- Token counts and stage timings for each agent run. Runs recorded before this stay NULL.

ALTER TABLE agent_runs
    ADD COLUMN IF NOT EXISTS embed_ms INT8 NULL,
    ADD COLUMN IF NOT EXISTS search_ms INT8 NULL,
    ADD COLUMN IF NOT EXISTS plan_ms INT8 NULL,
    ADD COLUMN IF NOT EXISTS input_tokens INT8 NULL,
    ADD COLUMN IF NOT EXISTS output_tokens INT8 NULL,
    ADD COLUMN IF NOT EXISTS embedding_tokens INT8 NULL;
