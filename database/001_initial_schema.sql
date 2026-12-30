-- AI Email Intelligence Platform
-- Initial PostgreSQL database and relational schema.
--
-- This file is intended to be run with psql. It is not executed automatically.
-- It creates the email_intelligence database only when it does not already
-- exist. Table statements intentionally do not use IF NOT EXISTS: this avoids
-- silently accepting or overwriting an unexpected existing schema.

\set ON_ERROR_STOP on

-- Run this statement while connected to any existing maintenance database
-- (for example, postgres). \gexec executes it only when the target database
-- is absent.
SELECT format('CREATE DATABASE %I', 'email_intelligence')
WHERE NOT EXISTS (
    SELECT 1
    FROM pg_database
    WHERE datname = 'email_intelligence'
)
\gexec

\connect email_intelligence

BEGIN;

CREATE TABLE companies (
    id BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    name TEXT NOT NULL,
    created_at TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE users (
    id BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    company_id BIGINT NOT NULL REFERENCES companies (id) ON DELETE RESTRICT,
    name TEXT NOT NULL,
    email TEXT NOT NULL,
    role TEXT NOT NULL,
    created_at TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP,
    CONSTRAINT users_company_email_key UNIQUE (company_id, email),
    CONSTRAINT users_company_id_id_key UNIQUE (company_id, id)
);

CREATE TABLE email_accounts (
    id BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    company_id BIGINT NOT NULL REFERENCES companies (id) ON DELETE RESTRICT,
    email_address TEXT NOT NULL,
    provider TEXT NOT NULL,
    created_at TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP,
    CONSTRAINT email_accounts_company_email_address_key UNIQUE (company_id, email_address),
    CONSTRAINT email_accounts_company_id_id_key UNIQUE (company_id, id)
);

CREATE TABLE categories (
    id BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    company_id BIGINT NOT NULL REFERENCES companies (id) ON DELETE RESTRICT,
    name TEXT NOT NULL,
    created_at TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP,
    CONSTRAINT categories_company_name_key UNIQUE (company_id, name),
    CONSTRAINT categories_company_id_id_key UNIQUE (company_id, id)
);

CREATE TABLE threads (
    id BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    company_id BIGINT NOT NULL REFERENCES companies (id) ON DELETE RESTRICT,
    gmail_thread_id TEXT NOT NULL,
    created_at TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP,
    CONSTRAINT threads_company_gmail_thread_id_key UNIQUE (company_id, gmail_thread_id),
    CONSTRAINT threads_company_id_id_key UNIQUE (company_id, id)
);

CREATE TABLE emails (
    id BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    company_id BIGINT NOT NULL REFERENCES companies (id) ON DELETE RESTRICT,
    email_account_id BIGINT NOT NULL,
    thread_id BIGINT NOT NULL,
    category_id BIGINT,
    gmail_message_id TEXT NOT NULL,
    sender TEXT NOT NULL,
    subject TEXT NOT NULL DEFAULT '',
    body TEXT NOT NULL DEFAULT '',
    received_at TIMESTAMPTZ NOT NULL,
    created_at TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP,
    CONSTRAINT emails_gmail_message_id_key UNIQUE (gmail_message_id),
    CONSTRAINT emails_company_email_account_fkey
        FOREIGN KEY (company_id, email_account_id)
        REFERENCES email_accounts (company_id, id) ON DELETE RESTRICT,
    CONSTRAINT emails_company_thread_fkey
        FOREIGN KEY (company_id, thread_id)
        REFERENCES threads (company_id, id) ON DELETE RESTRICT,
    CONSTRAINT emails_company_category_fkey
        FOREIGN KEY (company_id, category_id)
        REFERENCES categories (company_id, id) ON DELETE RESTRICT,
    CONSTRAINT emails_company_id_id_key UNIQUE (company_id, id)
);

CREATE TABLE attachments (
    id BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    email_id BIGINT NOT NULL REFERENCES emails (id) ON DELETE CASCADE,
    filename TEXT NOT NULL,
    mime_type TEXT NOT NULL,
    size BIGINT NOT NULL,
    gmail_attachment_id TEXT NOT NULL,
    CONSTRAINT attachments_size_nonnegative CHECK (size >= 0),
    CONSTRAINT attachments_email_gmail_attachment_id_key
        UNIQUE (email_id, gmail_attachment_id)
);

CREATE TABLE ai_interpretations (
    id BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    company_id BIGINT NOT NULL REFERENCES companies (id) ON DELETE RESTRICT,
    email_id BIGINT NOT NULL,
    category_id BIGINT,
    extracted_data JSONB NOT NULL DEFAULT '{}'::jsonb,
    classification_status TEXT NOT NULL,
    processed_at TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP,
    CONSTRAINT ai_interpretations_company_email_fkey
        FOREIGN KEY (company_id, email_id)
        REFERENCES emails (company_id, id) ON DELETE CASCADE,
    CONSTRAINT ai_interpretations_company_category_fkey
        FOREIGN KEY (company_id, category_id)
        REFERENCES categories (company_id, id) ON DELETE RESTRICT,
    CONSTRAINT ai_interpretations_classification_status_check
        CHECK (classification_status IN ('classified', 'needs_review'))
);

-- Foreign-key and common access-pattern indexes.
CREATE INDEX users_company_id_idx ON users (company_id);
CREATE INDEX email_accounts_company_id_idx ON email_accounts (company_id);
CREATE INDEX categories_company_id_idx ON categories (company_id);
CREATE INDEX threads_company_id_idx ON threads (company_id);

CREATE INDEX emails_company_id_idx ON emails (company_id);
CREATE INDEX emails_email_account_id_idx ON emails (email_account_id);
CREATE INDEX emails_thread_id_idx ON emails (thread_id);
CREATE INDEX emails_category_id_idx ON emails (category_id);
CREATE INDEX emails_company_received_at_idx ON emails (company_id, received_at DESC);

CREATE INDEX attachments_email_id_idx ON attachments (email_id);
CREATE INDEX ai_interpretations_company_id_idx ON ai_interpretations (company_id);
CREATE INDEX ai_interpretations_email_id_idx ON ai_interpretations (email_id);
CREATE INDEX ai_interpretations_category_id_idx ON ai_interpretations (category_id);
CREATE INDEX ai_interpretations_classification_status_idx
    ON ai_interpretations (classification_status);

COMMIT;
