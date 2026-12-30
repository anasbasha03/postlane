import psycopg
from psycopg.types.json import Jsonb
from schemas import EmailIngestionRequest, EmailIngestionResponse


class EmailAccountNotFoundError(Exception):
    pass


class EmailIngestionConflictError(Exception):
    pass


def ingest_email(connection: psycopg.Connection, company_id: int, payload: EmailIngestionRequest) -> EmailIngestionResponse:
    """Account-scoped idempotency; caller owns the transaction including job state."""
    if not connection.execute('SELECT id FROM email_accounts WHERE company_id=%s AND id=%s', (company_id,payload.email_account_id)).fetchone():
        raise EmailAccountNotFoundError
    scope = (company_id, payload.email_account_id, payload.gmail_message_id)
    connection.execute('SELECT pg_advisory_xact_lock(hashtextextended(%s,0))', (':'.join(map(str,scope)),))
    existing = connection.execute('SELECT id,thread_id FROM emails WHERE company_id=%s AND email_account_id=%s AND gmail_message_id=%s',scope).fetchone()
    if existing:
        row = existing
        if payload.source_metadata:
            connection.execute('''UPDATE emails SET body_html=coalesce(body_html,%s),
                recipients=CASE WHEN recipients='{}'::jsonb THEN %s ELSE recipients END,
                source_metadata=CASE WHEN source_metadata='{}'::jsonb THEN %s ELSE source_metadata END WHERE id=%s AND company_id=%s''',
                (payload.body_html,Jsonb(payload.recipients),Jsonb(payload.source_metadata),row['id'],company_id))
    else:
        thread = connection.execute('''INSERT INTO threads(company_id,email_account_id,gmail_thread_id) VALUES (%s,%s,%s)
            ON CONFLICT(company_id,email_account_id,gmail_thread_id) DO UPDATE SET gmail_thread_id=excluded.gmail_thread_id RETURNING id''',
            (company_id,payload.email_account_id,payload.gmail_thread_id)).fetchone()
        row = connection.execute('''INSERT INTO emails(company_id,email_account_id,thread_id,gmail_message_id,sender,subject,body,received_at,body_html,recipients,source_metadata)
            VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s) RETURNING id,thread_id''',
            (company_id,payload.email_account_id,thread['id'],payload.gmail_message_id,payload.sender,payload.subject,payload.body,payload.received_at,
             payload.body_html,Jsonb(payload.recipients),Jsonb(payload.source_metadata))).fetchone()
    if payload.provider_labels is not None:
        spam = any(label.upper() in ('SPAM','JUNK','JUNKEMAIL') for label in payload.provider_labels)
        if spam:
            from system_categories import spam_category
            spam_category(connection,company_id)
        connection.execute('UPDATE emails SET provider_labels=%s,provider_spam=%s,is_unread=%s,provider_deleted=FALSE WHERE id=%s AND company_id=%s',
            (payload.provider_labels,spam,payload.is_unread,row['id'],company_id))
    for attachment in payload.attachments:
        connection.execute('''INSERT INTO attachments(email_id,filename,mime_type,size,gmail_attachment_id) VALUES (%s,%s,%s,%s,%s)
            ON CONFLICT(email_id,gmail_attachment_id) DO NOTHING''',
            (row['id'],attachment.filename,attachment.mime_type,attachment.size,attachment.gmail_attachment_id))
    return EmailIngestionResponse(email_id=row['id'],thread_id=row['thread_id'],status='already_exists' if existing else 'created')
