-- Apply only after approval, connected to email_intelligence_demo.
BEGIN;
ALTER TABLE category_rules ADD COLUMN archived_at TIMESTAMPTZ;
COMMIT;
