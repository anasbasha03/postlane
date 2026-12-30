# Operations, sync and recovery

## Normal startup

Use the Start/Open desktop shortcut. At Windows sign-in the scheduled task starts `local_control.py supervise`. It launches the API and local n8n, waits for n8n readiness before starting the worker, and restarts failed child processes with exponential delay capped at five minutes. PostgreSQL's installed Windows service should be Automatic. Database outages produce safe API errors; the worker reconnects. Windows job ownership terminates child services if the supervisor exits. Stop and Restart operate only on that supervisor's owned child handles.

Technical status is available in **Mailbox settings → Advanced settings**, `GET /health/ready` (database connectivity), and the Status shortcut. The main mailbox screen shows the connected address, last sync and AI processing state. `/health` remains a lightweight liveness endpoint. API readiness does not imply Gmail or Anthropic availability. Log folder: `<data-dir>/logs`, with separate `application.jsonl`, `supervisor.jsonl`, `worker.jsonl` and `n8n.jsonl` files. Each rotates at 5 MB with five retained files. Records contain fixed event names, IDs/status codes and exception types, never passwords, OAuth tokens or raw email bodies. The n8n wrapper reduces raw process output to fixed operational events. Raw n8n execution content saving is disabled. Process crashes are visible as component restart events; the n8n editor and configuration help diagnose credential setup.

## Durable catch-up design

`mailbox_sync` stores enabled account, initial date, history checkpoint, in-progress page token, full-scan baseline history ID, next attempt, last success and connection error. `processing_jobs` stores account-scoped message IDs, ingest/classify work, attempts, due times, generation and leases.

For a new account, the worker snapshots Gmail's profile history ID, pages through Inbox and Spam messages from the configured date, and commits every discovered message job together with that page's progress. After the full list completes, the saved baseline becomes the incremental checkpoint. History pages thereafter enqueue added/deleted messages and label changes. There is no ten-message catch-up cap. A page is up to 100 records; further pages continue in subsequent cycles.

If Gmail rejects an expired history ID (404) or an expired page token, the worker performs a new full scan from the persisted start date. Existing messages are idempotent by company/account/provider-message ID. Google documents the history-expiration fallback in its [Gmail sync guide](https://developers.google.com/workspace/gmail/api/guides/sync). Checkpoints advance only after durable queue insertion, not after hoping an in-memory trigger completed.

Ingestion fetches the full message and retains decoded headers, text, optional HTML, recipients, labels, read state, original identifiers and attachment metadata. Sent-only and draft messages are excluded from a new Inbox/Spam import. Existing messages receive updated provider metadata without overwriting their original subject/text. A 404 during retrieval marks an existing copy provider-deleted; it does not delete the local email.

Jobs are claimed atomically with a lease. Gmail ingestion can reclaim interrupted work and retry up to eight times with increasing delays. Paid classification gets one automatic attempt: any failure, unusable output or interrupted attempt is held, and automatic AI pauses. An uncertain paid request is never replayed automatically. A generation counter preserves new provider events without resetting the AI attempt allowance. Ingest and classify commit separately, so an AI failure preserves the email. Discovery retries remain visible with a bounded delay; startup makes enabled mailboxes immediately due.

Spam follows provider labels (`SPAM`, `JUNK`, `JUNKEMAIL`). A stable `categories.system_role='spam'` selects the system category regardless of its numeric ID. Its archive/edit/delete and manual assignment are protected. Normal mail receives active non-Spam categories only, and persistence rejects a Spam interpretation for non-Spam provider mail. Human category confirmation remains preferred over ordinary AI suggestions. Provider Spam is the special authoritative classification.

## AI credits and pause/resume

Open **Mailbox settings → AI processing → Pause AI processing** to stop new semantic classification requests. The setting is saved in the DPAPI configuration and survives restart. Gmail discovery/ingestion, dashboard access and deterministic provider Spam organization continue. Ordinary queued classification jobs stay pending without consuming attempts; manual analysis returns a safe paused message. A request already started before pausing cannot be undone or refunded.

**Resume AI processing** continues eligible new emails awaiting their first attempt. It does not restart failed attempts or the historical backlog. The fixed `AI_AUTOMATIC_SINCE` arrival cutoff survives pause/resume and Windows restarts: mail arriving after that cutoff while the PC is off remains eligible when Gmail catch-up runs. Historical imports are stored without automatically being sent to Claude. Existing interpretations and human confirmations are reused by automatic processing. Read/unread changes, repeated Gmail pages and category edits do not request paid re-analysis.

The main screen shows AI state and the eligible pending count; the fixed cutoff is under **Advanced settings**. Resume is a single explicit click without a confirmation popup; it enables paid processing, and the backend spending protections are unchanged. Failed eligible emails can be explicitly retried from Advanced settings after investigating the error; older emails require individual Analyze again confirmation. Both retry/re-analysis actions may incur another charge. If another attempt fails, the automatic queue pauses again. Held historical failures are shown separately; completed/cleared job records are no longer displayed as current errors. Pause/resume is limited to the installation owner/admin and requires session/CSRF protection.

Only whitelisted readable email data reaches the classifier: selected body up to 8,000 characters, at most two earlier messages of 1,000 body characters each, and configured category instructions/extraction fields. Raw HTML, MIME/source headers and duplicate copies of the selected message are excluded. The serialized request is capped at 32,000 UTF-8 bytes; oversized guidance is rejected before calling n8n. These are input limits, not a dollar budget or an exact token count. Original stored email data remains intact. Concurrent analysis of one email is refused with a database advisory lock. The classifier workflow has node retries disabled, exposes truncation as a failure, and has a shorter execution timeout than its API caller.

## Backup

Double-click **Backup Postlane** on the desktop. The window displays the completed backup directory. Technician command:

```powershell
.\.venv\Scripts\python.exe deployment\backup.py --data "$env:LOCALAPPDATA\Postlane"
```

Optional `--destination D:\PrivatePostlaneBackups` chooses another location. Each backup gets a unique UTC timestamp directory; existing files are never overwritten. A `COMPLETE.json` marker is created only after all steps succeed. Included: custom-format PostgreSQL dump, whitelisted non-secret configuration, DPAPI-protected settings and a consistent customer n8n SQLite snapshot when present. The portable JSON omits passwords, keys and tokens. The backup utility restricts its new Windows directory to the current user and SYSTEM. The database dump still contains private emails/password hashes; protect/rotate external media. Backups do not auto-expire in this release. The legacy developer demo uses an existing external n8n store, so its backup does not copy that store; retain the original n8n Windows profile.

The encrypted settings can only be decrypted by the same Windows user/profile. The n8n snapshot needs the matching encryption key. On a different Windows installation, install fresh, restore the PostgreSQL data and reconnect Gmail/Anthropic; do not expect copied DPAPI files to decrypt. Keep an authorized independent recovery record for provider account ownership. Workflow-only exports can be re-created from the package.

## Restore safely

1. Stop Postlane. Keep the current database and backup intact.
2. Choose a COMPLETE backup and a new database name beginning `postlane_restore_`.
3. Run:

```powershell
.\.venv\Scripts\python.exe deployment\restore.py --data "$env:LOCALAPPDATA\Postlane" --backup "D:\PrivatePostlaneBackups\postlane-TIMESTAMP" --database postlane_restore_test
```

4. Type the required confirmation and enter the local PostgreSQL administrator password privately. The utility refuses an existing target database and restores to a newly created database owned by the application role. It uses a single restore transaction; failures retain the new target for inspection and never overwrite the source database.
5. Verify the restored database before use. To switch the installation automatically after restore, specify `--activate`; otherwise protected configuration remains unchanged. A second invocation cannot target the already-restored name. For activation after inspection, use technician configuration tooling or restore again with a different new name and `--activate`.
6. Start Postlane. Check login, email counts, categories and sync status. Catch-up resumes from the restored checkpoint; historical provider events outside the available history range trigger a date-range scan. Unknown/sending outbound rows are not automatically resent.

The script restores PostgreSQL, not an entire Windows profile. For an n8n-store recovery on the same Windows user, stop n8n, preserve the old store, restore `n8n.sqlite` as `<data-dir>/n8n/.n8n/database.sqlite` only after confirming the matching protected encryption key is available. Never mix a live WAL file from a different snapshot. This step is technician-operated; it is not performed by the database restore utility.

## Upgrades

Stop, back up, replace application files from a verified new release while retaining `.venv`, `runtime` and the private data directory, then run `deployment/Upgrade.ps1 -DataDir <data-dir>`. It backs up again, installs locked Python dependencies, runs the migration ledger and restarts. Never run first-time bootstrap against an existing customer database.

`schema_migrations` stores checksums and serializes application with a PostgreSQL advisory lock. Existing known 001–005 installations are adopted; 006 adds local sync/metadata/roles/queues. Existing email body records and company structures are preserved. Edited applied migrations are refused; future changes need a new migration. For n8n version/workflow changes follow release-specific instructions: do not reimport empty credential placeholders over a configured store.

The current sync/classifier workflow update can be applied while stopped with `deployment/update_workflows.py --data <data-dir>`. It retains credential references and the selected Claude model, backs up workflow metadata, and changes only those two workflows. An explicit `--model claude-haiku-4-5-20251001` selects the cheaper current default; omitted --model preserves the selection. Imported empty credential placeholders are used only on first installation.

Current classification defaults use Haiku 4.5 and a 1,000-token output ceiling. The output ceiling is not a per-call charge: actual input/output tokens determine cost. Successful provider responses produce an `ai_usage` log event containing email ID, model, token counts and automatic/manual origin, with no email bodies or keys. Analyze again intentionally makes another paid request even for an already-classified email; opening/refreshing mail does not.

## Technician configuration

Stop the app before changing runtime settings. `deployment/configure.py --data <data-dir>` displays a whitelist of non-secret settings only. Change settings using repeated `--set KEY=VALUE`, for example:

```powershell
.\.venv\Scripts\python.exe deployment\configure.py --data "$env:LOCALAPPDATA\Postlane" --set BACKUP_DIR=D:\PrivatePostlaneBackups
```

Changing the app port also requires a matching APP_ORIGIN. LAN configuration requires HTTPS APP_ORIGIN and certificate/key paths. Validation runs before saving the DPAPI file. This tool accepts no password/token arguments; provider credentials are edited in n8n. Restart afterward and verify Status.

## Local users and password recovery

The technician runs the packaged utility under the installation Windows user:

```powershell
.\.venv\Scripts\python.exe scripts\auth_admin.py --data "$env:LOCALAPPDATA\Postlane" create-user --login-name operator --name "Travel Operator" --role staff
.\.venv\Scripts\python.exe scripts\auth_admin.py --data "$env:LOCALAPPDATA\Postlane" reset-password --login-name operator
```

Passwords are entered privately twice, require at least 15 characters, and are hashed with Argon2. Staff can use email features; admin can also manage categories/settings. Password reset is restricted to this installation's company and revokes that user's sessions. No password/token is accepted as a command-line argument for these operations. There is no public password-reset or signup route.

## Troubleshooting

| Symptom | Check |
| --- | --- |
| Browser cannot connect | Start shortcut, Status, task history, port conflicts and `<data-dir>/logs` |
| Database temporarily unavailable | PostgreSQL Windows service, configured port, disk space, protected configuration |
| n8n unavailable | Allow cold startup time, check node installation and supervisor restart events |
| Mailbox disconnected/reconnect | Reauthorize the same Gmail credential in n8n, verify exact mailbox address in Postlane |
| No recent emails | Selected initial date, Inbox/Spam location, active account, worker heartbeat, next poll and failed jobs |
| Stored mail not classified | AI processing paused, Anthropic credential/credit, active non-Spam categories, retry queue; resume only after credits are available |
| Task runs under a different user | DPAPI is user-bound: use the installation user, never copy its configuration blindly |
| Send status unknown | Inspect Gmail Sent. Do not use the processing retry queue to send mail |
| Restore denied | Stop supervisor, use COMPLETE backup and a new `postlane_restore_*` target |

Setup and credential changes are technician tasks. Users need only sign in to Windows, open the app and use its settings/actions.
