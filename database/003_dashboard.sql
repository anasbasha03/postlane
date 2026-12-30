-- Dashboard configuration and reply history. Does not change original emails.
BEGIN;
CREATE TABLE category_rules (
    category_id BIGINT PRIMARY KEY,
    company_id BIGINT NOT NULL,
    description TEXT NOT NULL DEFAULT '',
    extraction_fields JSONB NOT NULL DEFAULT '[]'::jsonb,
    FOREIGN KEY (company_id, category_id) REFERENCES categories(company_id, id),
    CHECK (jsonb_typeof(extraction_fields) = 'array')
);
CREATE TABLE email_replies (
    id BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    company_id BIGINT NOT NULL,
    email_id BIGINT NOT NULL,
    user_id BIGINT NOT NULL,
    request_key UUID NOT NULL,
    body TEXT NOT NULL,
    recipient TEXT NOT NULL,
    status TEXT NOT NULL CHECK (status IN ('sending', 'sent', 'simulated', 'unknown')),
    provider_message_id TEXT,
    created_at TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP,
    FOREIGN KEY (company_id, email_id) REFERENCES emails(company_id, id),
    FOREIGN KEY (company_id, user_id) REFERENCES users(company_id, id),
    UNIQUE (company_id, request_key)
);
CREATE INDEX email_replies_email_idx ON email_replies(company_id, email_id, created_at);
COMMIT;
