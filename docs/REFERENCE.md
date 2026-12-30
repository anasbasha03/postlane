# Reference

Running the API, its endpoints and the tests. The introduction is the [README](../README.md).

See also [default categories](CLASSIFICATION_RULES.md) and [authentication](AUTHENTICATION_SETUP.md).

## Run the API

From the project root, start the development server with:

```powershell
.\.venv\Scripts\uvicorn.exe main:app --reload
```

The API is available at `http://127.0.0.1:8000`. Interactive Swagger
documentation is available at `http://127.0.0.1:8000/docs`.

## Development company context

`company_context.py` resolves authenticated user membership or a scoped automation
credential. For the existing local demo only, set both `AUTH_MODE=development`
and `APP_ENV=development` with `DEV_COMPANY_ID`. Never deploy those settings.
An absent AUTH_MODE defaults to authenticated access; invalid credentials do not
fall back to the demo company. See [authentication setup](AUTHENTICATION_SETUP.md).

## Database connection

`database.py` loads database connection settings from `.env` and creates psycopg
connections. Keep `.env` local and never commit database passwords or other
secrets.

## Endpoints

| Method | Path | Description |
| --- | --- | --- |
| GET | `/` | Basic API message |
| GET | `/health` | API health response |
| POST | `/auth/login` | Password login; sets an HttpOnly session cookie |
| GET | `/auth/me` | Current authenticated user and company |
| POST | `/auth/logout` | Revoke current session; requires CSRF token |
| GET | `/company` | Currently resolved company |
| GET | `/companies` | Current tenant's company list (one company in the current context) |
| GET | `/categories` | Categories for the current company |
| GET | `/categories/{category_id}/emails` | Emails for one category in the current company |
| GET | `/emails` | Emails for the current company, newest first |
| GET | `/emails/{email_id}` | One email when it belongs to the current company |
| POST | `/emails/ingest` | Store one normalized email for the current company |
| POST | `/emails/{email_id}/interpretation` | Store externally generated AI interpretation data |
| GET | `/emails/{email_id}/interpretation` | Read stored AI interpretation data for one email |

## Email ingestion

`POST /emails/ingest` accepts normalized email data from an external ingestion
source such as n8n. FastAPI resolves the tenant from `DEV_COMPANY_ID`; clients
must not send `company_id`.

```json
{
  "email_account_id": 1,
  "gmail_message_id": "gmail-message-id",
  "gmail_thread_id": "gmail-thread-id",
  "sender": "reservations@example.com",
  "subject": "Hotel Enquiry",
  "body": "Original email content is preserved here.",
  "received_at": "2026-09-24T10:30:00+00:00"
}
```

The endpoint validates that the email account belongs to the resolved company,
creates or reuses a company-scoped thread, and stores the original message only
when its Gmail message ID is new. Repeated delivery of the same message returns
an idempotent response instead of creating a duplicate:

```json
{
  "email_id": 42,
  "thread_id": 15,
  "status": "created"
}
```

or:

```json
{
  "email_id": 42,
  "thread_id": 15,
  "status": "already_exists"
}
```

## AI interpretation persistence

AI classification is performed outside FastAPI, for example by n8n. After
classification, the workflow can persist validated structured output with
`POST /emails/{email_id}/interpretation`.

```json
{
  "category_id": 2,
  "extracted_data": {
    "hotel_name": "Example Hotel"
  },
  "classification_status": "classified"
}
```

FastAPI resolves the company context, verifies that both the email and category
belong to that company, and creates or updates one interpretation for the
email. Clients must not send `company_id`.

`GET /emails/{email_id}/interpretation` returns the stored category, extracted
data, classification status, and processing timestamp only when the email is
available to the resolved company context.

## Run tests

```powershell
.\.venv\Scripts\python.exe scripts/test_isolated.py
```

This creates a randomly named disposable database, applies migrations, adds
synthetic data for two companies, runs all tests, then removes that exact test
database. The configured PostgreSQL role needs permission to create databases.
Use this runner instead of running write tests against development data.
Run database-independent tenant guard tests with:

```powershell
.\.venv\Scripts\python.exe -m unittest discover -s tests -p test_company_context.py -v
```
