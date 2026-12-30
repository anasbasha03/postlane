# Postlane

Postlane reads your Gmail inbox, sorts it with AI and pulls out the details that matter, such as company, role and next step.
It runs on your own Windows computer, so your mail is stored in your own database.

![Inbox with categories and AI labels](docs/media/inbox.png)

![An interview invitation with company, role, location and next step](docs/media/email.png)

*The people, companies and messages in these pictures are made up.*

## What it does

- **Sorts mail into your own categories** and extracts the fields you choose for each one.
- **Lets you decide:** uncertain results go to "Needs review", and your choice always overrides the AI's.
- **Sends and answers mail** from the same window, with a confirmation step and protection against sending twice.
- **Catches up by itself** after the computer was off, without importing a message twice.
- **Keeps AI costs under control:** each new mail gets one automatic attempt, and processing pauses when something fails.
- **Shows mail safely:** content is sanitized, scripts are blocked and external images load only when you allow them.

## How it works

```mermaid
flowchart LR
    G[Gmail] <--> N[n8n workflows]
    C[Claude AI] <--> N
    N <--> W[Sync worker]
    W <--> D[(PostgreSQL)]
    D <--> A[FastAPI]
    A <--> R[React app]
```

n8n holds the Gmail and Claude connections. A worker saves its position in PostgreSQL after each step, so an interrupted sync
continues where it stopped. FastAPI serves the app and checks on every request that the data belongs to the signed-in workspace.

Everything runs on your computer except Gmail and Claude, which need internet. Mail text is sent to Claude to be sorted.

**Built with** Python, FastAPI, PostgreSQL, React, TypeScript, n8n and Claude Haiku.

## Security

- Passwords are stored as Argon2 hashes; sessions use HttpOnly cookies with CSRF protection.
- Installation secrets are encrypted with Windows DPAPI and never stored in this repository.
- The app listens only on this computer, not on the network.

## Install and develop

You need Windows 10 or 11, Python 3.14, Node.js, PostgreSQL 18, a Gmail account and an Anthropic API key.

- [Install on a computer](docs/CUSTOMER_INSTALLATION.md)
- [Set up for development and run the tests](docs/DEVELOPER_SETUP.md)
- [Operation, backup and recovery](docs/LOCAL_OPERATIONS.md)
- [Reference: API endpoints and configuration](docs/REFERENCE.md)

The backend has 166 tests that run against a throwaway PostgreSQL database, with Gmail and AI calls mocked.
