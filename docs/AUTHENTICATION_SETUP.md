# Authentication setup

Implemented: password login, expiring/revocable server-side sessions, CSRF/origin
checks, login throttling shared through PostgreSQL, and scoped n8n bearer tokens.
Passwords use argon2-cffi. Session and automation token values are never stored
in plaintext in the database. Browser session cookies are Secure outside local
development, HttpOnly, SameSite=Strict and expire after eight hours.

## Database and initial enrollment

Apply database/002_authentication.sql once against email_intelligence. It creates
four additive tables and no default users or passwords. It deliberately fails
on existing tables; do not drop tables to rerun it. Existing company/user records
are reused. The original migration is unchanged.

Enroll an existing user from a local operator terminal (replace USER_ID):

```powershell
.\.venv\Scripts\python.exe scripts/auth_admin.py enroll --user-id USER_ID --login-name your-login
```

The password is prompted without echo and must have at least 15 characters.
Login names are globally unique, case-insensitive operator-assigned identifiers;
existing email addresses can still repeat across companies. Company identity
comes from the enrolled user's existing membership, never from the login body.
There is no public registration or default admin credential.

## Local authenticated mode

In local .env use:

```dotenv
APP_ENV=development
AUTH_MODE=authenticated
APP_ORIGIN=http://127.0.0.1:8000
```

Restart the server after configuration changes. Existing local n8n calls need a
scoped token once authenticated mode is enabled. The old local demo is retained
only with both APP_ENV=development and AUTH_MODE=development.

Serve the dashboard/API from one origin. In production use APP_ENV=production,
AUTH_MODE=authenticated and an exact HTTPS APP_ORIGIN (no trailing slash). Never
expose the demo mode. Restrict trusted proxy configuration; login throttling uses
the server's resolved client address, not a caller-supplied forwarded header.

## Browser contract

POST /auth/login with JSON login_name and password and the matching Origin header.
The response contains user (id, company_id, name, role) and csrf_token, and sets
the session cookie. Store csrf_token in browser session memory/sessionStorage;
send X-CSRF-Token and Origin on cookie-authenticated POST requests, including
POST /auth/logout. Requests need browser credentials enabled. GET /auth/me
returns membership, not the cookie or password. Logout revokes the server session.

Login errors are generic. Login validation never echoes submitted credentials.
Login attempts are limited to 10 per login name and 50 per client address in a
15-minute window, shared across application workers. Request body/access logging
must not capture passwords, Cookie or Authorization headers.

## n8n

Create a 30-day token locally for a specific company (replace COMPANY_ID):

```powershell
.\.venv\Scripts\python.exe scripts/auth_admin.py automation --company-id COMPANY_ID --scope emails:ingest --scope interpretations:write
```

The operator command displays the token once. Save it directly in n8n's credential
store, not a workflow JSON export or source file. Send Authorization: Bearer TOKEN.
These tokens can only POST /emails/ingest and/or POST /emails/{email_id}/interpretation
according to their scopes. They cannot browse mail, access /auth/me, or send replies.

Revoke a token using scripts/auth_admin.py revoke-automation (hidden prompt).
Rotation is create-new, update n8n, revoke-old. Dynamic category retrieval for
classification needs an explicitly scoped workflow endpoint in a later step;
the current automation token intentionally has no read scopes.

## Validation and remaining work

Run scripts/test_isolated.py. It uses only synthetic data in a disposable database.
Before launch: browser login UI, invitations/account onboarding, password reset,
MFA policy, expired-session/throttle-row cleanup, deployment TLS and proxy settings,
and security review. Authentication alone does not make the full product ready
for customers. No AI SDK or Gmail calls are added by this milestone.
