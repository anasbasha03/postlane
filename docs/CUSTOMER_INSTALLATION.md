# Windows customer installation

## What is installed

Each customer gets its own Windows installation, local PostgreSQL database, one primary company, local n8n credential store and chosen administrator password. React is built and served by FastAPI; there is no frontend development server. Company-aware queries remain to enforce access boundaries. Gmail and Anthropic need internet. No cloud hosting account is required.

The customer opens a desktop shortcut or `http://127.0.0.1:8010/app`. Default n8n editor: `http://localhost:5678`. Its internal worker uses the next port, 5679 by default. Ports are configurable at setup; the app port must differ from both n8n ports. The app does not expose n8n or PostgreSQL over the LAN by default.

## Prepare the release (developer/technician)

1. Run the backend test suite and frontend production build (see DEVELOPER_SETUP.md).
2. Run `python deployment/package.py --output <release-folder>` using the project virtual environment.
3. Transfer the resulting `Postlane-Windows-*.zip` to the customer's PC. `MANIFEST.json` contains SHA-256 checksums.

Packaging uses an allowlist. It excludes `.git`, `.venv`, `.local`, actual `.env`, caches, node_modules, provider tokens, logs and database dumps. The production frontend assets are included; the package is not a developer workspace copy. n8n is installed separately from its pinned npm distribution, not bundled with developer credentials.

## Fresh second-PC simulation: exact steps

1. Use a Windows 10/11 or Windows Server machine with a dedicated normal Windows user for the installation. Sign into that Windows user. Keep its profile; it owns the DPAPI configuration and scheduled task.
2. Install Python 3.14 (with PATH), Node.js LTS and PostgreSQL 18 from their official installers. Initialize PostgreSQL during installation and retain its administrator password privately. Set the PostgreSQL Windows service to Automatic in Services. A technician may instead run `deployment/setup.ps1 -InstallPrerequisites`; this invokes the official winget package IDs and preserves normal Windows UAC prompts. Finish the interactive PostgreSQL installer and reopen Setup afterward to refresh PATH.
3. Extract the release to a permanent writable location, for example `C:\Postlane`. Do not move it after registering startup. Verify the downloaded release before unblocking any Windows download restriction; do not globally disable execution policy.
4. Double-click `Setup.cmd`. It prompts for the PostgreSQL bin directory if it is not on PATH. The default private data directory is `%LOCALAPPDATA%\Postlane`. For custom ports/data location, the technician runs `deployment/setup.ps1 -DataDir D:\PostlaneData -Port 8010 -N8nPort 5678`.
5. Enter company name, administrator login and a password of at least 15 characters. Enter a NEW database name (default `postlane_customer`), PostgreSQL port and PostgreSQL administrator password when prompted. No default login is shipped. Existing database/role/config names cause setup to stop rather than overwrite data.
6. Setup creates a nonsuperuser application database role, applies migrations, seeds category definitions (not emails), installs Python dependencies and a pinned n8n runtime, creates protected configuration and imports workflows. Initial installation requires package-download access in addition to provider access. The frontend is already built in the release.
7. Setup registers a Task Scheduler task for this Windows user's sign-in and creates Start, Stop, Restart, Open, Status and Backup desktop shortcuts. The task restarts the supervisor if it exits; the supervisor restarts crashed components with a delay. PostgreSQL is managed by its own Windows service. Normal use needs no terminal or VS Code.
8. Open local n8n and finish its first-run owner setup. Use a separate strong owner password. Edit the imported **Postlane Gmail** credential and **Postlane Anthropic** credential as described below. Do not create differently named unreferenced credentials by accident.
9. Open Postlane and log in with the administrator created in step 5. Open **Mailbox settings → Connect Gmail** (or **Connection settings** for an existing connection), enter the authorized Gmail address and click **Verify and connect Gmail**. New messages are the default; to change initial history to last N days or a date, choose it under **Advanced settings → Email history** before verifying.
10. Wait for the first sync. Mailbox settings shows the connected address, last sync and account errors. Service status and processing activity are available under **Advanced settings**. Send a test email from an account you control; refresh the dashboard after processing. Verify normal Inbox mail never receives the provider Spam category.
11. Use Gmail to mark an authorized test message Spam, then verify its category becomes Spam without Claude choosing it. Move it back to Inbox and verify the label change is ingested. Label changes do not restart paid classification; use a deliberate individual analysis if needed. This product never changes Gmail's Spam labels itself.
12. Stop Postlane with its shortcut, send another authorized test email, start it again and verify that the missed email appears once. Repeat Start twice and check that only one installation runs. Restart Windows, sign into the installation user, and open the app without running commands.
13. Test compose/reply with your own recipient and confirm explicitly. Verify the message in Gmail Sent. Automated repository tests use mocks and do not send customer mail.
14. Create a backup and restore it into a separate database following LOCAL_OPERATIONS.md. Verify record counts before handover.

The installer scripts and runtime are implemented, but a clean second PC is a required technician acceptance test: repository testing on the development machine is not proof that its UAC, antivirus, proxy, installer or Task Scheduler policies match the customer's machine.

## Gmail OAuth setup and reconnect

Self-hosted n8n needs a custom Google OAuth client. In Google Cloud, enable Gmail API, configure the consent screen for the customer's organization/account, create a Web application OAuth client, and copy the exact redirect URI shown by the **Postlane Gmail** credential into Google's authorized redirect URIs. With default local ports it is normally `http://localhost:5678/rest/oauth2-credential/callback`. Enter Client ID/Client Secret in n8n, choose Sign in with Google and authorize the intended mailbox. Follow [n8n's official Google OAuth guide](https://docs.n8n.io/integrations/builtin/credentials/google/oauth-single-service/).

Google OAuth setup is authorization for the external Gmail API, not cloud hosting of this product. Use the scopes required by the read/send/reply nodes, and verify the consent screen with the customer. External OAuth apps left in Testing can require reauthorization after seven days; choose the appropriate publishing/verification path for the customer's use, following the official guide above.

On revocation/expiration, Mailbox settings reports reconnect/retry state. Edit the same Gmail credential in n8n, sign in again, then Verify and connect in Postlane. An existing mailbox retains its checkpoint. Changing to a different account creates/selects that account and disables the previous sync; previous emails are preserved. One connected Gmail credential is supported per installation in this release. Multiple local user records and mailbox history remain structurally supported; simultaneous independent Gmail credentials and Outlook are not implemented.

## Anthropic setup

Edit **Postlane Anthropic** in local n8n and enter the customer's API key there. Add provider credits/permissions as required. New installs use `claude-haiku-4-5-20251001`, with concise JSON output capped at 1,000 output tokens. The technician can select another supported Claude model in that node without application-source changes, or use `deployment/update_workflows.py --data <data-dir> --model claude-haiku-4-5-20251001` while stopped. Omitting --model preserves the existing selection. Run analysis on an authorized test email to verify actual access. A status label saying configured is not proof of credit balance or API uptime. Successful provider responses log model/input/output token counts without email content; pricing depends on the selected model and actual token usage.

Fresh setup records a fixed automatic-AI start time. New mail received after that time, including during shutdown, gets one automatic attempt. Importing older history stores it without automatically spending credits. **Mailbox settings → Pause AI processing** stops new paid classification while Gmail ingestion and provider Spam organization continue. Resume shows the eligible first-attempt queue and preserves the fixed cutoff. Failed or interrupted AI requests pause processing and are not replayed automatically. Investigate before deliberately retrying an individual email. Pausing cannot undo a provider request already in flight. Review the provider's supported model list before customer installation; model availability is external to this package.

Email text and bounded conversation context are sent to Anthropic. Attachment files and remote images are not sent. The model receives active company categories excluding provider Spam. FastAPI validates the result before persistence. Missing values do not automatically imply an uncertain category; ambiguous intent can be Needs review.

## Security and runtime paths

- `settings.dpapi` is encrypted for the installation's Windows user using DPAPI. Setup restricts the data directory to that user and SYSTEM. Do not copy this file into source control or share it as plaintext.
- n8n stores OAuth/API credentials encrypted in its local SQLite database; its encryption key is passed from protected configuration. Do not lose the Windows profile/configuration. Do not reuse the developer's n8n store for a customer.
- The application role has no PostgreSQL superuser, role-creation or database-creation privileges. It owns its application database to permit migrations. The administrator's PostgreSQL password is used transiently by setup and is not saved.
- Sessions use Argon2 password hashes, opaque tokens stored as hashes, HttpOnly/SameSite cookies, origin/CSRF checks, throttling and eight-hour expiry. Loopback HTTP cannot use a Secure cookie; HTTPS enables Secure cookies. Development authentication bypass is rejected by the customer launcher.
- Default API bind is loopback only. For LAN use, configure APP_HOST, an HTTPS APP_ORIGIN, SSL_CERTFILE and SSL_KEYFILE with `deployment/configure.py`, install a trusted certificate, and explicitly configure the Windows firewall. The launcher refuses insecure LAN HTTP. A LAN certificate/firewall wizard is not included.
- No public signup, SaaS billing or cloud tenant provisioning is installed.
- n8n telemetry, templates, update notifications and optional catalogs are disabled by runtime configuration. No application update service is installed. Package installation still needs Python/npm download access; provider OAuth may require Google's authentication domains.

## Commercial handover

The package is your application plus setup scripts that install n8n separately. n8n is not permissively licensed for every commercial/embedded product arrangement. Confirm that your sale/support model complies with [n8n's current license terms](https://docs.n8n.io/sustainable-use-license/) before distribution; technical packaging is not a license grant.

Handover record: Windows installation user, app folder, private data folder, PostgreSQL service/version/bin path, database name, app/n8n ports, admin login (password handed over privately), OAuth project owner, Anthropic account owner, backup location, successful stop/start catch-up test, successful backup restore test, and reconnect procedure.

## Known scope limits

- Automatic start occurs after the installation Windows user signs in, not before login. An unattended office server needs a technician-configured service account/scheduled task with appropriate logon rights; do not rely on an interactive task on a permanently logged-out server.
- Setup is PowerShell plus a packaged production frontend, not a signed MSI/EXE installer. Prerequisites, OAuth consent and provider keys require technician/customer interaction once.
- Provider-deleted messages cannot be recovered from Gmail; already stored copies remain. Sync cannot fetch mail that arrived and was permanently deleted before any successful sync.
- The dashboard defaults to Today. This week (Monday onward), This month and Lifetime filter the list, summary cards and category counts together, using the browser's timezone. Older messages remain stored.
- Email HTML is sanitized using DOMPurify and displayed in a script-free sandbox. Sender CSS and blank spacer blocks are removed for readable spacing and light/dark themes. Links open separately. Supported inline Gmail images (PNG/JPEG/GIF/WebP, at most 3 MB each) load on demand without permanent file storage. External images require Show images, since loading them can notify the sender. Rendering preserves message content rather than every sender layout detail. Attachment downloads, antivirus scanning, rich-text compose and AI image understanding remain outside this release.
- Opening an unread email marks it read in Gmail and updates the dashboard. Failed Gmail updates remain unread and show a safe error. Gmail authorization must permit `gmail.modify`; reconnect if the previous credential was read-only.
- Unknown sending outcomes require Gmail Sent inspection; there is no autonomous delivery retry or bounce tracking.
- Local password-reset/user provisioning is technician-operated using the packaged `scripts/auth_admin.py --data <data-dir>` utility (see LOCAL_OPERATIONS.md); no customer self-service password recovery or MFA is included.
- Windows administrators and the installation Windows user can access local business data. DPAPI and file permissions do not replace disk encryption or protection of the Windows account.
