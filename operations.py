"""Local administrator status, connection and recovery controls."""
from datetime import datetime, timedelta, timezone
import os
from urllib.request import urlopen
from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, ConfigDict, Field
from typing import Literal
from dashboard import User, require_owner
from database import get_db_connection
from gmail_provider import gmail, ProviderError
from system_categories import spam_category
from installation import ai_processing_paused,automatic_ai_since,ai_pause_reason

router=APIRouter(prefix='/dashboard',tags=['Local operations'])


@router.get('/system')
def system_status(user:User):
    require_owner(user)
    cutoff=automatic_ai_since()
    with get_db_connection() as c:
        accounts=c.execute('''SELECT a.id,a.email_address,s.enabled,s.initial_since,s.last_success_at,s.connection_status,s.last_error,s.failures
            FROM email_accounts a LEFT JOIN mailbox_sync s ON s.email_account_id=a.id AND s.company_id=a.company_id
            WHERE a.company_id=%s ORDER BY a.id''',(user['company_id'],)).fetchall()
        jobs=c.execute('''SELECT kind,status,count(*) AS count FROM processing_jobs WHERE company_id=%s GROUP BY kind,status''',(user['company_id'],)).fetchall()
        failed=c.execute('''SELECT j.id,j.kind,j.status,j.attempts,j.last_error,j.updated_at,
            (j.kind<>'classify' OR e.provider_spam OR %s::timestamptz IS NULL OR e.received_at>=%s) AS automatic_eligible
            FROM processing_jobs j LEFT JOIN emails e ON e.company_id=j.company_id
            AND e.email_account_id=j.email_account_id AND e.gmail_message_id=j.provider_message_id
            WHERE j.company_id=%s AND (j.status='failed' OR j.last_error IS NOT NULL)
            ORDER BY j.updated_at DESC LIMIT 30''',(cutoff,cutoff,user['company_id'])).fetchall()
        worker=c.execute("SELECT heartbeat,status,heartbeat>CURRENT_TIMESTAMP-INTERVAL '5 minutes' AS alive FROM local_runtime WHERE name='worker'").fetchone()
        eligible=c.execute('''SELECT count(*) AS count FROM processing_jobs j
            JOIN mailbox_sync s ON s.company_id=j.company_id AND s.email_account_id=j.email_account_id AND s.enabled
            JOIN emails e ON e.company_id=j.company_id AND e.email_account_id=j.email_account_id AND e.gmail_message_id=j.provider_message_id
            WHERE j.company_id=%s AND j.kind='classify' AND j.status='pending' AND j.attempts=0
            AND NOT e.provider_spam AND (%s::timestamptz IS NULL OR e.received_at>=%s)
            AND NOT EXISTS(SELECT 1 FROM categories c WHERE c.company_id=e.company_id AND c.id=e.category_id AND c.system_role IS DISTINCT FROM 'spam')
            AND NOT EXISTS(SELECT 1 FROM ai_interpretations i JOIN categories c ON c.company_id=i.company_id AND c.id=i.category_id
                WHERE i.company_id=e.company_id AND i.email_id=e.id AND c.system_role IS DISTINCT FROM 'spam')''',
            (user['company_id'],cutoff,cutoff)).fetchone()['count']
    try:
        with urlopen(os.getenv('N8N_HEALTH_URL','http://127.0.0.1:5678/healthz/readiness'),timeout=2) as response:
            n8n=response.status==200
    except Exception: n8n=False
    return {'backend':'online','database':'online','n8n':'online' if n8n else 'unavailable',
        'anthropic_configured':bool(os.getenv('N8N_CLASSIFY_URL')),'worker':worker,'accounts':accounts,'jobs':jobs,'failures':failed,
        'ai_processing_paused':ai_processing_paused(),
        'automatic_ai_since':cutoff,'automatic_ai_pending':eligible,
        'ai_pause_reason':ai_pause_reason(),
        'n8n_editor':os.getenv('N8N_EDITOR_URL','http://localhost:5678'),'deployment':'local'}


class AIProcessingSetting(BaseModel):
    model_config=ConfigDict(extra='forbid')
    paused:bool


@router.post('/ai/processing')
def set_ai_processing(payload:AIProcessingSetting,user:User):
    require_owner(user)
    # The local flag controls one installation's provider connection, never another company.
    primary=os.getenv('LOCAL_COMPANY_ID','')
    if primary.isdigit():
        if int(primary)!=user['company_id']: raise HTTPException(404,'Installation was not found.')
    else:
        with get_db_connection() as c:
            if not c.execute('SELECT 1 FROM local_settings WHERE company_id=%s',(user['company_id'],)).fetchone():
                raise HTTPException(404,'Installation was not found.')
    directory=os.getenv('POSTLANE_DATA_DIR')
    if not directory: raise HTTPException(503,'Protected local configuration is not available.')
    from local_config import read_config,save_config
    try:
        settings=read_config(directory);settings['AI_PROCESSING_PAUSED']='true' if payload.paused else 'false'
        settings.pop('AI_PAUSE_REASON',None)
        save_config(directory,settings)
    except Exception:
        raise HTTPException(503,'Could not save protected AI processing settings.') from None
    return {'ai_processing_paused':payload.paused}


class MailboxSetup(BaseModel):
    model_config=ConfigDict(extra='forbid')
    email_address:str=Field(min_length=3,max_length=254)
    mode:Literal['new','days','since']='new'
    days:int=Field(default=7,ge=1,le=3650)
    since:datetime|None=None

    def start(self):
        now=datetime.now(timezone.utc)
        if self.mode=='days': return now-timedelta(days=self.days)
        if self.mode=='since':
            if self.since is None or self.since.tzinfo is None or self.since>now:
                raise HTTPException(422,'Choose a past start date with a timezone.')
            return self.since
        return now


@router.post('/mailbox/connect')
def connect_mailbox(payload:MailboxSetup,user:User):
    require_owner(user)
    since=payload.start()
    try: profile=gmail('profile')
    except ProviderError:
        raise HTTPException(503,'Connect or reauthorize Gmail in the local n8n credentials page, then verify again.') from None
    address=profile.get('emailAddress','')
    if address.lower()!=payload.email_address.strip().lower():
        raise HTTPException(409,'The authorized Gmail account does not match that email address.')
    with get_db_connection() as c:
        account=c.execute("SELECT id FROM email_accounts WHERE company_id=%s AND lower(email_address)=lower(%s) AND provider='gmail'",(user['company_id'],address)).fetchone()
        if not account:
            account=c.execute("INSERT INTO email_accounts(company_id,email_address,provider) VALUES (%s,%s,'gmail') RETURNING id",(user['company_id'],address)).fetchone()
        c.execute('UPDATE mailbox_sync SET enabled=FALSE WHERE company_id=%s',(user['company_id'],))
        c.execute('''INSERT INTO mailbox_sync(company_id,email_account_id,initial_since,enabled,connection_status) VALUES (%s,%s,%s,TRUE,'connected')
            ON CONFLICT(email_account_id) DO UPDATE SET enabled=TRUE,failures=0,last_error=NULL,next_sync_at=CURRENT_TIMESTAMP,connection_status='connected' ''',
            (user['company_id'],account['id'],since))
        c.execute('''INSERT INTO local_settings(company_id,sending_account_id) VALUES (%s,%s)
            ON CONFLICT(company_id) DO UPDATE SET sending_account_id=excluded.sending_account_id''',(user['company_id'],account['id']))
        spam_category(c,user['company_id'])
    return {'status':'connected','email_address':address,'account_id':account['id']}


@router.post('/mailbox/{account_id}/sync')
def sync_now(account_id:int,user:User):
    require_owner(user)
    with get_db_connection() as c:
        if not c.execute('UPDATE mailbox_sync SET next_sync_at=CURRENT_TIMESTAMP WHERE company_id=%s AND email_account_id=%s AND enabled RETURNING email_account_id',(user['company_id'],account_id)).fetchone():
            raise HTTPException(404,'Active mailbox was not found.')
    return {'status':'scheduled'}


@router.post('/mailbox/{account_id}/rescan')
def rescan(account_id:int,payload:MailboxSetup,user:User):
    require_owner(user)
    since=payload.start()
    with get_db_connection() as c:
        if not c.execute('''UPDATE mailbox_sync SET initial_since=%s,history_id=NULL,full_history_id=NULL,page_token=NULL,
            next_sync_at=CURRENT_TIMESTAMP,failures=0 WHERE company_id=%s AND email_account_id=%s RETURNING email_account_id''',(since,user['company_id'],account_id)).fetchone():
            raise HTTPException(404,'Mailbox was not found.')
    return {'status':'rescan_scheduled'}


@router.post('/jobs/{job_id}/retry')
def retry_job(job_id:int,user:User):
    require_owner(user)
    with get_db_connection() as c:
        job=c.execute('SELECT * FROM processing_jobs WHERE id=%s AND company_id=%s FOR UPDATE',(job_id,user['company_id'])).fetchone()
        if not job:raise HTTPException(404,'Retryable job was not found.')
        if job['kind']=='classify':
            cutoff=automatic_ai_since()
            email=c.execute('SELECT received_at,provider_spam FROM emails WHERE company_id=%s AND email_account_id=%s AND gmail_message_id=%s',
                (user['company_id'],job['email_account_id'],job['provider_message_id'])).fetchone()
            if email and not email['provider_spam'] and cutoff and email['received_at']<cutoff:
                raise HTTPException(409,'This email predates automatic AI. Open the email and analyze it individually if needed.')
        row=c.execute("UPDATE processing_jobs SET status='pending',attempts=0,last_error=NULL,next_attempt_at=CURRENT_TIMESTAMP WHERE id=%s AND company_id=%s AND status IN ('failed','pending') RETURNING id",(job_id,user['company_id'])).fetchone()
    if not row: raise HTTPException(404,'Retryable job was not found.')
    return {'status':'scheduled'}
