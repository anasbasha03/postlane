# Developer setup and verification

Use Python 3.14, PostgreSQL 18 and Node.js LTS. Install Python dependencies from `deployment/requirements.lock` in a virtual environment. For tests install the development dependencies with `uv sync` (the project lock includes the FastAPI test client dependency). `frontend/package-lock.json` is the frontend lockfile; use `npm.cmd ci`, then `npm.cmd run build`.

Copy `.env.example` to an ignored `.env` only for development and fill local database settings privately. Customer runtime uses `settings.dpapi`, never a developer `.env`. The original developer `email_intelligence` database is not upgraded by demo/customer scripts unless explicitly selected by the operator. Tests create randomly named `aei_test_*` databases and drop only that exact generated name.

```powershell
.\.venv\Scripts\python.exe scripts\test_isolated.py
cd frontend
npm.cmd run build
node ui-check.mjs
node compose-check.mjs
node operations-check.mjs
node email-check.mjs
```

The browser checks require the local app serving built assets and mock API mutations. `smoke.mjs` uses demo logins and existing records, so its fixture assumptions differ from a clean customer installation. Real-send smoke tests are opt-in and are never part of ordinary verification. Do not point rollback-isolated integration tests at a customer database.

Additional development recovery drills: `scripts/verify_backup_restore.py --data .local/customer-runtime` restores to a new disposable database and retains the backup; `scripts/verify_customer_bootstrap.py` verifies the clean database/role/admin setup and removes only its generated test database/role. `scripts/verify_n8n_setup.py` imports workflows into a separate ignored test n8n store. These are technician/developer verification utilities, not customer startup commands.

Key modules:

- `sync_engine.py`: transactional discovery checkpoints, durable jobs, bounded retry.
- Paid AI gets one automatic attempt; only Gmail retrieval uses automatic retries. `tests/test_ai_spending.py` covers failure circuit breaking, duplicate events, interrupted calls, backlog cutoff, payload bounds and offline n8n parsing.
- `gmail_provider.py`: n8n Gmail bridge transport and sanitized errors.
- `mail_normalization.py`: MIME/header decoding and attachment metadata.
- `system_categories.py`: stable provider Spam role.
- `operations.py`: authenticated admin connection, health and retry endpoints.
- `installation.py`, `local_config.py`: installation boundaries and Windows DPAPI.
- `local_control.py`, `windows_job.py`: customer lifecycle and child-process ownership.
- `migrations.py`: checksum migration ledger and legacy adoption.
- `deployment/`: first install, workflows, startup, backup/restore, upgrade and packaging.

Email HTML uses DOMPurify's narrow tag/attribute allowlist, no sender CSS, and a script-free sandbox iframe. Plain text is React-escaped; links permit explicit safe protocols. External images require user consent. Inline Gmail images are tenant/account-scoped and checked for supported raster formats/size. Raw provider contents remain untrusted. AI runs only through n8n; no AI SDK was added to FastAPI. The worker has no sending/reply job kind. `tests/test_email_display.py` and `email-check.mjs` cover the date filter, read state, rich content and image boundaries.

Existing endpoints remain. Added admin endpoints: `GET /dashboard/system`, `POST /dashboard/mailbox/connect`, `POST /dashboard/mailbox/{id}/sync`, `POST /dashboard/mailbox/{id}/rescan`, `POST /dashboard/jobs/{id}/retry`, `POST /dashboard/ai/processing` with `{ "paused": true }` or `{ "paused": false }`; readiness: `GET /health/ready`. Mailbox identity is verified using Gmail profile; company always comes from the session. Checkpoint configuration never comes from untrusted email content.

Ordinary tests mock external providers and make no paid AI calls. The isolated runner removes `POSTLANE_DATA_DIR` from its test environment so tests cannot touch live protected settings. The paused-processing tests verify that ingestion and deterministic Spam continue while paid jobs remain untouched, and cover administrative authorization, CSRF, protected persistence and safe configuration errors. Do not resume live AI or run live provider tests without checking the customer's credit budget.
