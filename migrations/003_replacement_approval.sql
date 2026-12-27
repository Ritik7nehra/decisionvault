-- A change that contradicts an active decision waits for a person: it is 'proposed'
-- until approved (then 'active') or turned down ('rejected').

ALTER TABLE memories DROP CONSTRAINT IF EXISTS check_status;

-- statement-break

ALTER TABLE memories ADD CONSTRAINT IF NOT EXISTS memories_status_check
CHECK (status IN ('active', 'superseded', 'proposed', 'rejected'));
