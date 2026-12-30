BEGIN;
ALTER TABLE categories ADD COLUMN IF NOT EXISTS system_role TEXT;
CREATE UNIQUE INDEX IF NOT EXISTS categories_system_role_key ON categories(company_id,system_role) WHERE system_role IS NOT NULL;
UPDATE categories c SET system_role='spam' WHERE c.id=(SELECT min(x.id) FROM categories x WHERE x.company_id=c.company_id AND lower(x.name)='spam')
AND NOT EXISTS (SELECT 1 FROM categories s WHERE s.company_id=c.company_id AND s.system_role='spam');
ALTER TABLE emails ADD COLUMN IF NOT EXISTS provider_labels TEXT[];
ALTER TABLE emails ADD COLUMN IF NOT EXISTS provider_spam BOOLEAN NOT NULL DEFAULT FALSE;
ALTER TABLE emails ADD COLUMN IF NOT EXISTS is_unread BOOLEAN;
ALTER TABLE emails ADD COLUMN IF NOT EXISTS recipients JSONB NOT NULL DEFAULT '{}'::jsonb;
ALTER TABLE emails ADD COLUMN IF NOT EXISTS body_html TEXT;
ALTER TABLE emails ADD COLUMN IF NOT EXISTS source_metadata JSONB NOT NULL DEFAULT '{}'::jsonb;
ALTER TABLE emails ADD COLUMN IF NOT EXISTS provider_deleted BOOLEAN NOT NULL DEFAULT FALSE;
CREATE UNIQUE INDEX IF NOT EXISTS emails_account_message_key ON emails(company_id,email_account_id,gmail_message_id);
ALTER TABLE emails DROP CONSTRAINT IF EXISTS emails_gmail_message_id_key;
ALTER TABLE threads ADD COLUMN IF NOT EXISTS email_account_id BIGINT;
UPDATE threads t SET email_account_id=s.account FROM (SELECT thread_id,min(email_account_id) account FROM emails GROUP BY thread_id HAVING count(DISTINCT email_account_id)=1) s WHERE t.id=s.thread_id AND t.email_account_id IS NULL;
CREATE UNIQUE INDEX IF NOT EXISTS threads_account_message_key ON threads(company_id,email_account_id,gmail_thread_id);
ALTER TABLE threads DROP CONSTRAINT IF EXISTS threads_company_gmail_thread_id_key;
CREATE TABLE IF NOT EXISTS mailbox_sync (
    email_account_id BIGINT PRIMARY KEY,
    company_id BIGINT NOT NULL,
    enabled BOOLEAN NOT NULL DEFAULT FALSE,
    initial_since TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP,
    history_id TEXT,
    full_history_id TEXT,
    page_token TEXT,
    last_success_at TIMESTAMPTZ,
    next_sync_at TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP,
    failures INTEGER NOT NULL DEFAULT 0,
    connection_status TEXT NOT NULL DEFAULT 'disconnected',
    last_error TEXT,
    FOREIGN KEY(company_id,email_account_id) REFERENCES email_accounts(company_id,id)
);
CREATE TABLE IF NOT EXISTS processing_jobs (
    id BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    company_id BIGINT NOT NULL,
    email_account_id BIGINT NOT NULL,
    provider_message_id TEXT NOT NULL,
    kind TEXT NOT NULL CHECK(kind IN ('ingest','classify')),
    status TEXT NOT NULL DEFAULT 'pending' CHECK(status IN ('pending','running','done','failed')),
    attempts INTEGER NOT NULL DEFAULT 0,
    generation BIGINT NOT NULL DEFAULT 1,
    next_attempt_at TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP,
    locked_until TIMESTAMPTZ,
    last_error TEXT,
    updated_at TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP,
    FOREIGN KEY(company_id,email_account_id) REFERENCES email_accounts(company_id,id),
    UNIQUE(company_id,email_account_id,provider_message_id,kind)
);
CREATE INDEX IF NOT EXISTS processing_jobs_ready_idx ON processing_jobs(status,next_attempt_at);
CREATE TABLE IF NOT EXISTS local_runtime (
    name TEXT PRIMARY KEY,
    heartbeat TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP,
    status TEXT NOT NULL DEFAULT 'starting'
);
CREATE TABLE IF NOT EXISTS local_settings (
    company_id BIGINT PRIMARY KEY REFERENCES companies(id),
    sending_account_id BIGINT NOT NULL,
    FOREIGN KEY(company_id,sending_account_id) REFERENCES email_accounts(company_id,id)
);
COMMIT;
