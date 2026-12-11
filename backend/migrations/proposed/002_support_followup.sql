-- Proposed additive migration. Review and back up the target before applying.
-- No schema changes are performed by importing the application or running inference.
BEGIN;
ALTER TABLE academic_interventions ADD COLUMN IF NOT EXISTS outcome TEXT;
ALTER TABLE academic_interventions ADD COLUMN IF NOT EXISTS closed_at TIMESTAMPTZ;
ALTER TABLE academic_interventions ADD COLUMN IF NOT EXISTS reminded_due_date DATE;
ALTER TABLE academic_interventions ADD COLUMN IF NOT EXISTS reminded_at TIMESTAMPTZ;
ALTER TABLE academic_interventions ADD COLUMN IF NOT EXISTS reminded_advisor_id INTEGER REFERENCES advisors(advisor_id) ON DELETE SET NULL;
COMMIT;
