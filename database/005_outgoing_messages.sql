-- Standalone composed mail: no dependency on an incoming email.
BEGIN;
CREATE TABLE outgoing_messages (
    id BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    company_id BIGINT NOT NULL REFERENCES companies(id),
    email_account_id BIGINT NOT NULL,
    user_id BIGINT NOT NULL,
    request_key UUID NOT NULL,
    to_addresses TEXT[] NOT NULL CHECK (cardinality(to_addresses) BETWEEN 1 AND 50),
    cc_addresses TEXT[] NOT NULL DEFAULT '{}',
    bcc_addresses TEXT[] NOT NULL DEFAULT '{}',
    subject TEXT NOT NULL,
    body TEXT NOT NULL,
    status TEXT NOT NULL CHECK (status IN ('sending','sent','unknown')),
    provider_message_id TEXT,
    created_at TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP,
    sent_at TIMESTAMPTZ,
    FOREIGN KEY (company_id,email_account_id) REFERENCES email_accounts(company_id,id),
    FOREIGN KEY (company_id,user_id) REFERENCES users(company_id,id),
    UNIQUE (company_id,request_key)
);
CREATE INDEX outgoing_messages_company_created_idx ON outgoing_messages(company_id,created_at DESC);
COMMIT;
