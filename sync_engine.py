"""Durable Gmail discovery and processing; no sending operations are retried here."""
from datetime import datetime, timedelta, timezone
import logging
from fastapi import HTTPException
from database import get_db_connection
from gmail_provider import gmail, ProviderError
from ingestion import ingest_email
from mail_normalization import normalize_gmail
from installation import ai_processing_paused,automatic_ai_since,pause_ai_after_failure

log=logging.getLogger('postlane.sync')
MAX_ATTEMPTS=8


def enqueue(connection, company, account, message_id, kind, refresh=False):
    connection.execute('''INSERT INTO processing_jobs(company_id,email_account_id,provider_message_id,kind) VALUES (%s,%s,%s,%s)
        ON CONFLICT(company_id,email_account_id,provider_message_id,kind) DO UPDATE SET
        generation=processing_jobs.generation+1, status=CASE WHEN processing_jobs.status='running' THEN 'running' ELSE 'pending' END,
        attempts=CASE WHEN processing_jobs.kind='classify' THEN processing_jobs.attempts ELSE 0 END,
        next_attempt_at=CURRENT_TIMESTAMP,last_error=NULL,updated_at=CURRENT_TIMESTAMP
        WHERE %s''', (company,account,message_id,kind,refresh))


def discover(account_id, provider=gmail):
    """Persist each page and all discovered jobs in ONE transaction before advancing."""
    with get_db_connection() as c:
        state=c.execute('''SELECT s.*,a.email_address FROM mailbox_sync s JOIN email_accounts a ON a.id=s.email_account_id AND a.company_id=s.company_id
            WHERE s.email_account_id=%s AND s.enabled AND s.next_sync_at<=CURRENT_TIMESTAMP FOR UPDATE OF s SKIP LOCKED''',(account_id,)).fetchone()
        if not state: return
        try:
            # Verify that the operator has not accidentally connected a different mailbox.
            profile=provider('profile')
            if profile.get('emailAddress','').lower()!=state['email_address'].lower():
                raise ProviderError(403,'Connected Gmail does not match the configured mailbox. Reconnect the correct account.')
            if not state['history_id']:
                if not state['full_history_id']:
                    state['full_history_id']=str(profile['historyId'])
                result=provider('list',since=int(state['initial_since'].timestamp()),page_token=state['page_token'])
                ids={m['id'] for m in result.get('messages',[])}
                next_history=state['full_history_id']
            else:
                result=provider('history',history_id=state['history_id'],page_token=state['page_token'])
                ids=set()
                for record in result.get('history',[]):
                    for key in ('messagesAdded','labelsAdded','labelsRemoved','messagesDeleted'):
                        ids.update(x['message']['id'] for x in record.get(key,[]))
                next_history=str(result.get('historyId',state['history_id']))
            for mid in ids:
                enqueue(c,state['company_id'],account_id,mid,'ingest',refresh=True)
            page=result.get('nextPageToken')
            c.execute('''UPDATE mailbox_sync SET page_token=%s,history_id=%s,full_history_id=%s,
                last_success_at=CASE WHEN %s::text IS NULL THEN CURRENT_TIMESTAMP ELSE last_success_at END,
                next_sync_at=CURRENT_TIMESTAMP+(%s * INTERVAL '1 second'),failures=0,last_error=NULL,connection_status='connected'
                WHERE email_account_id=%s''',(page,state['history_id'] if page else next_history,
                state['full_history_id'] if page else None,page,0 if page else 60,account_id))
            log.info('sync_page',extra={'account':account_id,'count':len(ids)})
        except ProviderError as error:
            if error.code in (404,400) and (state['history_id'] or state['page_token']):
                # A stale history/page token never causes the missing interval to be skipped.
                c.execute('''UPDATE mailbox_sync SET history_id=NULL,full_history_id=NULL,page_token=NULL,next_sync_at=CURRENT_TIMESTAMP,
                    last_error='History expired; scanning the configured date range again.',connection_status='catching_up' WHERE email_account_id=%s''',(account_id,))
            else:
                failures=state['failures']+1
                c.execute('''UPDATE mailbox_sync SET failures=%s,last_error=%s,connection_status=%s,
                    next_sync_at=CURRENT_TIMESTAMP+(%s * INTERVAL '1 second') WHERE email_account_id=%s''',
                    (failures,str(error),'reconnect_needed' if error.code in (401,403) else 'retrying',min(1800,15*2**min(failures,7)),account_id))
                log.warning('sync_retry',extra={'account':account_id,'code':error.code})


def claim_job():
    with get_db_connection() as c:
        # An interrupted paid call may already have been billed. Never replay it.
        interrupted=c.execute("""UPDATE processing_jobs SET status='failed',locked_until=NULL,
            last_error='AI attempt was interrupted; outcome is uncertain. Automatic retry is disabled.',updated_at=CURRENT_TIMESTAMP
            WHERE kind='classify' AND status='running' AND locked_until<CURRENT_TIMESTAMP RETURNING id""").fetchall()
        c.execute("""UPDATE processing_jobs j SET status='failed',locked_until=NULL,
            last_error='Previous AI attempt needs review. Automatic retry is disabled.',updated_at=CURRENT_TIMESTAMP
            WHERE kind='classify' AND status='pending' AND attempts>0
            AND NOT EXISTS(SELECT 1 FROM emails e WHERE e.company_id=j.company_id AND e.email_account_id=j.email_account_id
                AND e.gmail_message_id=j.provider_message_id AND e.provider_spam)""")
        if interrupted:pause_ai_after_failure()
        return c.execute('''WITH candidate AS (
            SELECT j.id FROM processing_jobs j JOIN mailbox_sync s ON s.email_account_id=j.email_account_id AND s.company_id=j.company_id
            WHERE s.enabled AND ((j.status='pending' AND j.next_attempt_at<=CURRENT_TIMESTAMP) OR (j.status='running' AND j.locked_until<CURRENT_TIMESTAMP))
            AND (%s OR j.kind<>'classify' OR EXISTS(SELECT 1 FROM emails e WHERE e.company_id=j.company_id AND e.email_account_id=j.email_account_id AND e.gmail_message_id=j.provider_message_id AND e.provider_spam))
            ORDER BY j.next_attempt_at,j.id FOR UPDATE OF j SKIP LOCKED LIMIT 1)
            UPDATE processing_jobs j SET status='running',attempts=attempts+1,locked_until=CURRENT_TIMESTAMP+INTERVAL '3 minutes',updated_at=CURRENT_TIMESTAMP
            FROM candidate WHERE j.id=candidate.id RETURNING j.*''',(not ai_processing_paused(),)).fetchone()


def finish(connection, job):
    connection.execute('''UPDATE processing_jobs SET status=CASE WHEN generation=%s THEN 'done' ELSE 'pending' END,
        locked_until=NULL,last_error=NULL,updated_at=CURRENT_TIMESTAMP WHERE id=%s''',(job['generation'],job['id']))


def process_one(provider=gmail, classifier=None):
    job=claim_job()
    if not job: return False
    try:
        if job['kind']=='ingest':
            with get_db_connection() as c:
                address=c.execute('SELECT email_address FROM email_accounts WHERE id=%s AND company_id=%s',(job['email_account_id'],job['company_id'])).fetchone()['email_address']
                # Serialize provider label reads with dashboard mark-read so a stale
                # UNREAD snapshot cannot overwrite a just-completed read operation.
                scope=f"{job['company_id']}:{job['email_account_id']}:{job['provider_message_id']}"
                c.execute('SELECT pg_advisory_xact_lock(hashtextextended(%s,0))',(scope,))
                if provider('profile').get('emailAddress','').lower()!=address.lower():
                    raise ProviderError(403,'Reconnect the configured Gmail mailbox.')
                try:
                    message=provider('get',message_id=job['provider_message_id'])
                except ProviderError as error:
                    if error.code!=404: raise
                    c.execute('UPDATE emails SET provider_deleted=TRUE WHERE company_id=%s AND email_account_id=%s AND gmail_message_id=%s',
                        (job['company_id'],job['email_account_id'],job['provider_message_id']))
                    finish(c,job)
                    return True
                payload=normalize_gmail(message,job['email_account_id'])
                existing=c.execute('SELECT id,provider_spam FROM emails WHERE company_id=%s AND email_account_id=%s AND gmail_message_id=%s',
                    (job['company_id'],job['email_account_id'],job['provider_message_id'])).fetchone()
                # Do not import Sent-only/draft mail or backfill earlier than the chosen start date.
                since=c.execute('SELECT initial_since FROM mailbox_sync WHERE email_account_id=%s',(job['email_account_id'],)).fetchone()['initial_since']
                if existing or (payload.received_at>=since and set(payload.provider_labels or []) & {'INBOX','SPAM'}):
                    result=ingest_email(c,job['company_id'],payload)
                    provider_spam='SPAM' in (payload.provider_labels or [])
                    cutoff=automatic_ai_since()
                    # Repeated sync/read/label events must not request paid re-analysis.
                    # Historical imports remain available for deliberate manual analysis.
                    if provider_spam or (not existing and (cutoff is None or payload.received_at>=cutoff)):
                        enqueue(c,job['company_id'],job['email_account_id'],job['provider_message_id'],'classify',
                            refresh=bool(provider_spam and existing and not existing['provider_spam']))
                    if provider_spam:
                        from system_categories import spam_category
                        spam_category(c,job['company_id'])
                finish(c,job)
        else:
            with get_db_connection() as c:
                email=c.execute('SELECT id FROM emails WHERE company_id=%s AND email_account_id=%s AND gmail_message_id=%s',
                    (job['company_id'],job['email_account_id'],job['provider_message_id'])).fetchone()
            if email:
                if classifier is None:
                    from dashboard import classify_for_company
                    classifier=lambda eid,cid:classify_for_company(eid,cid,automatic=True)
                classifier(email['id'],job['company_id'])
            with get_db_connection() as c: finish(c,job)
    except Exception as error:
        # Never persist/log exception text containing provider content, URLs or credentials.
        code=error.code if isinstance(error,ProviderError) else error.status_code if isinstance(error,HTTPException) else 503
        message=('Reconnect Gmail in n8n.' if code in (401,403) else 'Processing failed. Check service status and retry.')
        if isinstance(error,HTTPException):
            from dashboard import AI_ERRORS
            if error.detail in AI_ERRORS.values(): message=error.detail
        paid_job=job['kind']=='classify'
        paused_before_call=paid_job and isinstance(error,HTTPException) and error.detail==AI_ERRORS['ai_paused']
        if paid_job and not paused_before_call:
            # Stop the entire automatic queue after the first failure, including invalid
            # output, lost responses or persistence failures that may already be billed.
            pause_ai_after_failure()
        with get_db_connection() as c:
            c.execute('''UPDATE processing_jobs SET status=%s,last_error=%s,locked_until=NULL,
                attempts=attempts-%s,next_attempt_at=CURRENT_TIMESTAMP+(%s * INTERVAL '1 second'),updated_at=CURRENT_TIMESTAMP WHERE id=%s''',
                ('pending' if paused_before_call else 'failed' if paid_job or job['attempts']>=MAX_ATTEMPTS else 'pending',
                 message,int(paused_before_call),min(3600,15*2**min(job['attempts'],8)),job['id']))
        log.warning('job_retry',extra={'job':job['id'],'code':code,'attempt':job['attempts']})
    return True


def tick():
    with get_db_connection() as c:
        c.execute("INSERT INTO local_runtime(name,status) VALUES ('worker','running') ON CONFLICT(name) DO UPDATE SET heartbeat=CURRENT_TIMESTAMP,status='running'")
        accounts=c.execute('SELECT email_account_id FROM mailbox_sync WHERE enabled AND next_sync_at<=CURRENT_TIMESTAMP').fetchall()
    for account in accounts: discover(account['email_account_id'])
    for _ in range(10):
        if not process_one(): break
        with get_db_connection() as c:
            c.execute("UPDATE local_runtime SET heartbeat=CURRENT_TIMESTAMP WHERE name='worker'")
