"""Authenticated dashboard operations and n8n integration boundaries."""

import json
import os
import logging
import re
import psycopg
from datetime import datetime, timedelta, timezone
from contextlib import contextmanager
from contextvars import ContextVar
from email.utils import parseaddr
from typing import Annotated, Literal
from urllib.error import URLError
from urllib.request import Request as WebRequest, urlopen
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, ConfigDict, Field
from psycopg.types.json import Jsonb

from authentication import get_session
from company_context import get_development_company_id
from database import get_db_connection
from installation import configured_account,ai_processing_paused,automatic_ai_since
from interpretations import persist_interpretation
from schemas import InterpretationPersistenceRequest
from mail_normalization import readable_text

router = APIRouter(prefix="/dashboard", tags=["Dashboard"])
workflow_router = APIRouter(prefix='/workflow', tags=['Automation'])
AI_ERRORS = {
    'ai_paused': 'AI processing is paused. Resume it in System & mailbox when provider credits are available.',
    'anthropic_credit': 'Anthropic credits or billing need attention in the provider account.',
    'anthropic_credentials': 'Reconnect the Anthropic API credential in local n8n.',
    'anthropic_rate_limit': 'Anthropic is rate limiting requests. Automatic AI has stopped; retry only after checking the provider.',
    'anthropic_model': 'Select an available Claude model in the local n8n classifier workflow.',
    'anthropic_unavailable': 'Anthropic is unavailable. Check the local n8n classifier credential and network.',
    'invalid_ai_json': 'The classifier returned invalid JSON. Automatic retry is disabled to avoid another charge.',
    'ai_output_truncated': 'The classifier output was incomplete. Automatic retry is disabled to avoid another charge.',
}
User = Annotated[dict, Depends(get_session)]
_snapshot = ContextVar('dashboard_snapshot', default=None)
_snapshot_time = ContextVar('dashboard_snapshot_time', default=None)
Period = Literal['today', 'week', 'month', 'lifetime']


def period_bounds(period, utc_offset_minutes=0, now=None):
    """Calendar periods in the viewer's timezone; week starts on Monday."""
    if period == 'lifetime':
        return None
    local = (now or datetime.now(timezone.utc)).astimezone(timezone(timedelta(minutes=utc_offset_minutes)))
    start = local.replace(hour=0, minute=0, second=0, microsecond=0)
    if period == 'today':
        end = start + timedelta(days=1)
    elif period == 'week':
        start -= timedelta(days=start.weekday())
        end = start + timedelta(days=7)
    else:
        start = start.replace(day=1)
        end = (start.replace(day=28) + timedelta(days=4)).replace(day=1)
    return start.astimezone(timezone.utc), end.astimezone(timezone.utc)


def period_condition(period, utc_offset_minutes):
    bounds = period_bounds(period, utc_offset_minutes, _snapshot_time.get())
    return (" AND e.received_at >= %s AND e.received_at < %s", list(bounds)) if bounds else ('', [])


@contextmanager
def read_connection():
    existing = _snapshot.get()
    if existing is not None:
        yield existing
    else:
        with get_db_connection() as connection:
            connection.execute('SET TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY')
            yield connection


@router.get('/workspace')
def workspace(user: User, q: str = Query('',max_length=200), category_id: int | None = None,
              view: Literal['all','review','pending']='all', page: int=Query(1,ge=1), limit: int=Query(20,ge=1,le=100),
              period: Period='today', utc_offset_minutes: int=Query(0,ge=-840,le=840)):
    with read_connection() as connection:
        token=_snapshot.set(connection)
        clock_token=_snapshot_time.set(datetime.now(timezone.utc))
        try:
            return {'overview':overview(user,period,utc_offset_minutes),
                    'mail':list_emails(user,q,category_id,view,page,limit,period,utc_offset_minutes)}
        finally:
            _snapshot_time.reset(clock_token)
            _snapshot.reset(token)


def email_for(connection, company, email_id):
    row = connection.execute("""SELECT e.*, a.email_address AS account_address, t.gmail_thread_id
        FROM emails e JOIN email_accounts a ON a.id=e.email_account_id AND a.company_id=e.company_id
        JOIN threads t ON t.id=e.thread_id AND t.company_id=e.company_id
        WHERE e.id=%s AND e.company_id=%s""", (email_id, company)).fetchone()
    if row is None:
        raise HTTPException(404, "Email was not found.")
    return row


def categories_for(connection, company):
    return connection.execute("""SELECT c.id,c.name,c.created_at,c.system_role,
        coalesce(r.description,'') AS description, coalesce(r.extraction_fields,'[]'::jsonb) AS extraction_fields,
        (to_jsonb(r)->>'archived_at') AS archived_at
        FROM categories c LEFT JOIN category_rules r ON r.category_id=c.id AND r.company_id=c.company_id
        WHERE c.company_id=%s ORDER BY c.id""", (company,)).fetchall()


# Manual categorization stored in emails.category_id takes precedence over AI.
# Otherwise the most recently processed classified interpretation drives the view.
MAIL_JOIN = """FROM emails e
    LEFT JOIN LATERAL (SELECT * FROM ai_interpretations i WHERE i.email_id=e.id AND i.company_id=e.company_id
        ORDER BY i.processed_at DESC,i.id DESC LIMIT 1) i ON TRUE
    LEFT JOIN categories spam ON spam.company_id=e.company_id AND spam.system_role='spam'
    LEFT JOIN categories c ON c.company_id=e.company_id AND c.id=CASE WHEN e.provider_spam THEN spam.id ELSE coalesce(CASE WHEN e.category_id IS DISTINCT FROM spam.id THEN e.category_id END,
        CASE WHEN i.classification_status='classified' AND i.category_id IS DISTINCT FROM spam.id THEN i.category_id END) END
"""


@router.get("/overview")
def overview(user: User, period: Period='today', utc_offset_minutes: int=Query(0,ge=-840,le=840)):
    date_filter, date_params = period_condition(period, utc_offset_minutes)
    with read_connection() as connection:
        company = connection.execute("SELECT id,name FROM companies WHERE id=%s", (user["company_id"],)).fetchone()
        counts = connection.execute("""SELECT count(*) AS total,
            count(*) FILTER (WHERE c.id IS NOT NULL) AS categorized,
            count(*) FILTER (WHERE NOT e.provider_spam AND c.id IS NULL AND i.classification_status='needs_review' AND i.category_id IS DISTINCT FROM spam.id) AS needs_review,
            count(*) FILTER (WHERE c.id IS NULL AND (i.id IS NULL OR i.category_id=spam.id)) AS pending """ + MAIL_JOIN +
            " WHERE e.company_id=%s" + date_filter, [user["company_id"]]+date_params).fetchone()
        categories = categories_for(connection, user["company_id"])
        grouped = connection.execute("SELECT c.id,count(*) AS count " + MAIL_JOIN +
            " WHERE e.company_id=%s" + date_filter + " GROUP BY c.id", [user["company_id"]]+date_params).fetchall()
        count_map = {row["id"]: row["count"] for row in grouped}
        for category in categories:
            category["count"] = count_map.get(category["id"], 0)
    return {"company": company, "counts": counts, "categories": categories,
            "reply_mode": os.getenv("REPLY_MODE", "disabled"),
            "classification_connected": bool(os.getenv("N8N_CLASSIFY_URL")),
            "demo": os.getenv("DEMO_MODE") == "true"}


@router.get("/emails")
def list_emails(user: User, q: str = Query('', max_length=200), category_id: int | None = None,
                view: Literal['all','review','pending'] = 'all', page: int = Query(1, ge=1), limit: int = Query(20, ge=1, le=100),
                period: Period='today', utc_offset_minutes: int=Query(0,ge=-840,le=840)):
    date_filter, date_params = period_condition(period, utc_offset_minutes)
    condition = " WHERE e.company_id=%s" + date_filter
    params = [user["company_id"]] + date_params
    if category_id is not None:
        condition += " AND c.id=%s"
        params.append(category_id)
    if q:
        condition += " AND (e.subject ILIKE %s OR e.sender ILIKE %s OR e.body ILIKE %s)"
        params.extend(['%' + q + '%'] * 3)
    if view == 'review':
        condition += " AND NOT e.provider_spam AND c.id IS NULL AND i.classification_status='needs_review' AND i.category_id IS DISTINCT FROM spam.id"
    elif view == 'pending':
        condition += " AND c.id IS NULL AND (i.id IS NULL OR i.category_id=spam.id)"
    with read_connection() as connection:
        if category_id is not None and not connection.execute("SELECT id FROM categories WHERE id=%s AND company_id=%s", (category_id,user["company_id"])).fetchone():
            raise HTTPException(404, 'Category was not found.')
        total = connection.execute("SELECT count(*) AS count " + MAIL_JOIN + condition, params).fetchone()['count']
        rows = connection.execute("""SELECT e.id,e.sender,e.subject,left(e.body,2000) AS preview,e.received_at,e.is_unread,e.provider_spam,
            (left(e.gmail_message_id,5)='demo-') AS is_sample,
            c.name AS category,c.id AS category_id,
            CASE WHEN e.provider_spam THEN 'provider_spam'
                WHEN e.category_id IS NOT NULL AND e.category_id IS DISTINCT FROM spam.id THEN 'reviewed'
                WHEN i.category_id=spam.id THEN 'pending' ELSE coalesce(i.classification_status,'pending') END AS classification_status
            """ + MAIL_JOIN + condition + " ORDER BY e.received_at DESC,e.id DESC LIMIT %s OFFSET %s", params+[limit,(page-1)*limit]).fetchall()
    for row in rows:
        row['preview'] = ' '.join(readable_text(row['preview']).split())[:180]
    return {"items": rows, "total": total, "page": page, "limit": limit}


@router.get("/emails/{email_id}")
def detail(email_id: int, user: User):
    with get_db_connection() as connection:
        email = email_for(connection, user['company_id'], email_id)
        interpretation = connection.execute("""SELECT i.id,i.category_id,c.name AS category,i.extracted_data,i.classification_status,i.processed_at
            FROM ai_interpretations i LEFT JOIN categories c ON c.id=i.category_id AND c.company_id=i.company_id
            WHERE i.company_id=%s AND i.email_id=%s ORDER BY i.processed_at DESC,i.id DESC LIMIT 1""", (user['company_id'],email_id)).fetchone()
        replies = connection.execute("SELECT id,body,recipient,status,created_at FROM email_replies WHERE company_id=%s AND email_id=%s ORDER BY created_at", (user['company_id'],email_id)).fetchall()
        thread = connection.execute("SELECT id,subject,body,sender,received_at FROM emails WHERE company_id=%s AND email_account_id=%s AND thread_id=%s ORDER BY received_at,id", (user['company_id'],email['email_account_id'],email['thread_id'])).fetchall()
        attachments = connection.execute('SELECT filename,mime_type,size FROM attachments WHERE email_id=%s ORDER BY id', (email_id,)).fetchall()
        sender_account = configured_account(connection,user['company_id'])
    can_reply = os.getenv('REPLY_MODE')=='simulation' or (not email['gmail_message_id'].startswith('demo-') and str(email['email_account_id'])==sender_account)
    return {"email": email, "interpretation": interpretation, "replies": replies, "thread": thread, "can_reply": can_reply, "attachments": attachments}


class CategoryChoice(BaseModel):
    model_config = ConfigDict(extra='forbid')
    category_id: int = Field(gt=0)


@router.post("/emails/{email_id}/category")
def assign_category(email_id: int, payload: CategoryChoice, user: User):
    with get_db_connection() as connection:
        email = email_for(connection,user['company_id'],email_id)
        target = connection.execute('SELECT system_role FROM categories WHERE company_id=%s AND id=%s', (user['company_id'],payload.category_id)).fetchone()
        if email['provider_spam'] or (target and target['system_role']=='spam'):
            raise HTTPException(409,'Spam follows your mailbox provider. Move the message out of Spam in Gmail before changing its category.')
        lock_category(connection,user['company_id'],payload.category_id)
        if any(c['id']==payload.category_id and c['archived_at'] for c in categories_for(connection,user['company_id'])):
            raise HTTPException(409,'Restore the archived category before assigning emails.')
        if not connection.execute("SELECT id FROM categories WHERE id=%s AND company_id=%s", (payload.category_id,user['company_id'])).fetchone():
            raise HTTPException(404,'Category was not found.')
        connection.execute("UPDATE emails SET category_id=%s WHERE id=%s AND company_id=%s", (payload.category_id,email_id,user['company_id']))
    return {"status": "reviewed"}


class CategorySettings(BaseModel):
    model_config = ConfigDict(extra='forbid')
    name: str = Field(min_length=1,max_length=100)
    description: str = Field(default='',max_length=3000)
    extraction_fields: list[str] = Field(default_factory=list,max_length=30)


def require_owner(user):
    if user['role'] not in ('owner','admin'):
        raise HTTPException(403,'Company administrator access is required.')


def lock_category(connection, company, category):
    if not connection.execute('SELECT id FROM categories WHERE company_id=%s AND id=%s FOR UPDATE', (company,category)).fetchone():
        raise HTTPException(404,'Category was not found.')


def protect_system_category(connection, company, category):
    row=connection.execute('SELECT system_role FROM categories WHERE company_id=%s AND id=%s',(company,category)).fetchone()
    if row and row['system_role']:
        raise HTTPException(409,'This system category is managed by your mailbox provider.')


@router.put('/categories/{category_id}')
def edit_category(category_id: int, payload: CategorySettings, user: User):
    require_owner(user)
    name=payload.name.strip()
    if name.lower() in ('spam','junk'):
        raise HTTPException(409,'Spam is a reserved provider-managed category.')
    fields=[f.strip() for f in payload.extraction_fields]
    if not name or any(not f or len(f)>80 for f in fields) or len(fields)!=len(set(fields)):
        raise HTTPException(422,'Enter a category name and unique, nonempty extraction fields.')
    try:
        with get_db_connection() as connection:
            lock_category(connection,user['company_id'],category_id)
            protect_system_category(connection,user['company_id'],category_id)
            connection.execute('UPDATE categories SET name=%s WHERE company_id=%s AND id=%s',(name,user['company_id'],category_id))
            connection.execute('''INSERT INTO category_rules(category_id,company_id,description,extraction_fields) VALUES (%s,%s,%s,%s)
                ON CONFLICT(category_id) DO UPDATE SET description=excluded.description,extraction_fields=excluded.extraction_fields''',
                (category_id,user['company_id'],payload.description,Jsonb(fields)))
    except psycopg.errors.UniqueViolation:
        raise HTTPException(409,'A category with this name already exists.') from None
    return {'status':'updated'}


class ArchiveChoice(BaseModel):
    model_config = ConfigDict(extra='forbid')
    archived: bool


@router.post('/categories/{category_id}/archive')
def archive_category(category_id: int,payload: ArchiveChoice,user: User):
    require_owner(user)
    with get_db_connection() as connection:
        lock_category(connection,user['company_id'],category_id)
        protect_system_category(connection,user['company_id'],category_id)
        if not connection.execute("SELECT 1 FROM information_schema.columns WHERE table_schema='public' AND table_name='category_rules' AND column_name='archived_at'").fetchone():
            raise HTTPException(503,'Category archiving awaits the approved database migration.')
        connection.execute('''INSERT INTO category_rules(category_id,company_id,archived_at) VALUES (%s,%s,CASE WHEN %s THEN CURRENT_TIMESTAMP END)
            ON CONFLICT(category_id) DO UPDATE SET archived_at=excluded.archived_at''',(category_id,user['company_id'],payload.archived))
    return {'status':'archived' if payload.archived else 'restored'}


@router.delete('/categories/{category_id}')
def delete_category(category_id: int,user: User):
    require_owner(user)
    try:
        with get_db_connection() as connection:
            lock_category(connection,user['company_id'],category_id)
            protect_system_category(connection,user['company_id'],category_id)
            used=connection.execute('''SELECT EXISTS(SELECT 1 FROM emails WHERE company_id=%s AND category_id=%s)
                OR EXISTS(SELECT 1 FROM ai_interpretations WHERE company_id=%s AND category_id=%s) AS used''',
                (user['company_id'],category_id,user['company_id'],category_id)).fetchone()['used']
            if used:
                raise HTTPException(409,'This category has email or AI history. Archive it instead; no emails will be deleted.')
            connection.execute('DELETE FROM category_rules WHERE company_id=%s AND category_id=%s',(user['company_id'],category_id))
            connection.execute('DELETE FROM categories WHERE company_id=%s AND id=%s',(user['company_id'],category_id))
    except psycopg.errors.ForeignKeyViolation:
        raise HTTPException(409,'Category is in use. Archive it instead.') from None
    return {'status':'deleted'}


@router.post('/categories', status_code=201)
def add_category(payload: CategorySettings,user: User):
    require_owner(user)
    name = payload.name.strip()
    if name.lower() in ('spam','junk'):
        raise HTTPException(409,'Spam is a reserved provider-managed category.')
    if not name or any(not field.strip() or len(field)>80 for field in payload.extraction_fields):
        raise HTTPException(422,'Category name and extraction field names must be valid.')
    with get_db_connection() as connection:
        row = connection.execute("INSERT INTO categories(company_id,name) VALUES (%s,%s) ON CONFLICT (company_id,name) DO NOTHING RETURNING id", (user['company_id'],name)).fetchone()
        if not row:
            raise HTTPException(409,'A category with this name already exists.')
        connection.execute("INSERT INTO category_rules(category_id,company_id,description,extraction_fields) VALUES (%s,%s,%s,%s)", (row['id'],user['company_id'],payload.description,Jsonb(payload.extraction_fields)))
    return row


def call_workflow(setting, payload):
    url = os.getenv(setting)
    secret = os.getenv('N8N_WEBHOOK_SECRET')
    if not url or not secret:
        raise HTTPException(503,'The n8n workflow is not connected. Open the setup guide.')
    request = WebRequest(url, data=json.dumps(payload,default=str,ensure_ascii=False,separators=(',',':')).encode(), headers={
        'Content-Type':'application/json', 'X-Workflow-Secret':secret}, method='POST')
    try:
        with urlopen(request, timeout=100 if setting=='N8N_CLASSIFY_URL' else 45) as response:
            data = response.read(1_000_001)
            if len(data)>1_000_000:
                raise ValueError('Response too large')
            return json.loads(data)
    except (URLError,TimeoutError,ValueError):
        raise HTTPException(502,'The workflow did not return a valid result. Check n8n before retrying.') from None


@router.post('/emails/{email_id}/classify')
def classify(email_id: int,user: User):
    return classify_for_company(email_id, user['company_id'])


@workflow_router.post('/emails/{email_id}/classify')
def workflow_classify(email_id: int, company_id: Annotated[int, Depends(get_development_company_id)]):
    return classify_for_company(email_id, company_id,automatic=True)


def classify_for_company(email_id, company_id, *, automatic=False):
    with get_db_connection() as connection:
        email = email_for(connection,company_id,email_id)
        # Serialize requests for this email across API/worker processes. A concurrent
        # request must never produce a second paid provider invocation.
        lock=connection.execute('SELECT pg_try_advisory_xact_lock(hashtextextended(%s,0)) AS acquired',
            (f'ai-classify:{company_id}:{email_id}',)).fetchone()
        if not lock['acquired']:raise HTTPException(409,'This email is already being analyzed.')
        if email['provider_spam']:
            from system_categories import spam_category
            category_id = spam_category(connection,company_id)
            return persist_interpretation(connection,company_id,email_id,InterpretationPersistenceRequest(category_id=category_id,extracted_data={},classification_status='classified'))
        if automatic:
            cutoff=automatic_ai_since()
            if cutoff is not None and email['received_at']<cutoff:
                return None  # Retained historical email; never charge it on resume.
            existing=connection.execute('''SELECT i.id FROM ai_interpretations i JOIN categories c
                ON c.id=i.category_id AND c.company_id=i.company_id
                WHERE i.company_id=%s AND i.email_id=%s AND c.system_role IS DISTINCT FROM 'spam' LIMIT 1''',
                (company_id,email_id)).fetchone()
            human=connection.execute("SELECT 1 FROM categories WHERE company_id=%s AND id=%s AND system_role IS DISTINCT FROM 'spam'",
                (company_id,email['category_id'])).fetchone()
            if existing or human:return None
        if ai_processing_paused():
            raise HTTPException(503,AI_ERRORS['ai_paused'])
        categories = categories_for(connection,company_id)
        categories = [c for c in categories if not c['archived_at'] and c['system_role']!='spam']
        conversation = connection.execute('''SELECT id,left(sender,320) AS sender,left(subject,500) AS subject,left(body,1000) AS body,received_at
            FROM emails WHERE company_id=%s AND email_account_id=%s AND thread_id=%s
            AND (received_at,id)<(%s,%s) ORDER BY received_at DESC,id DESC LIMIT 2''',
            (company_id,email['email_account_id'],email['thread_id'],email['received_at'],email_id)).fetchall()
        if not categories:
            raise HTTPException(409,'Add or restore an active category before analyzing emails.')
        # Explicit whitelist: never send HTML, raw headers, MIME metadata or duplicate
        # copies of the selected email to the paid model.
        selected={'id':email_id,'company_id':company_id,'sender':email['sender'][:320],
            'subject':email['subject'][:500],'body':email['body'][:8000],'received_at':email['received_at']}
        request={'email':selected,'categories':[{k:c[k] for k in ('id','name','description','extraction_fields')} for c in categories],
            'conversation':list(reversed(conversation))}
        if len(json.dumps(request,default=str,ensure_ascii=False,separators=(',',':')).encode())>32000:
            raise HTTPException(422,'Classification input is too large. Shorten category guidance before analyzing.')
        result=call_workflow('N8N_CLASSIFY_URL',request)
        if isinstance(result,dict):
            result=dict(result)
            usage=result.pop('_provider_usage',None)
            # Diagnose spending with token counts, never email content or credentials.
            # Provider metadata is separate from the stored interpretation.
            if isinstance(usage,dict) and isinstance(usage.get('model'),str) and re.fullmatch(r'claude-[a-z0-9-]{1,90}',usage['model']):
                if all(type(usage.get(key)) is int and 0<=usage[key]<=1_000_000 for key in ('input_tokens','output_tokens')):
                    logging.getLogger('postlane.classification').info('ai_usage',extra={
                        'email_id':email_id,'model':usage['model'],'input_tokens':usage['input_tokens'],
                        'output_tokens':usage['output_tokens'],'automatic':automatic})
        if isinstance(result,dict) and result.get('workflow_error') in AI_ERRORS:
            raise HTTPException(503,AI_ERRORS[result['workflow_error']])
        try:
            payload=InterpretationPersistenceRequest.model_validate(result)
            json.dumps(payload.extracted_data,allow_nan=False)
        except ValueError:
            raise HTTPException(502,'The classifier returned an invalid interpretation.') from None
        if payload.category_id not in {c['id'] for c in categories}:
            raise HTTPException(502,'The classifier returned an invalid category.')
        lock_category(connection, company_id, payload.category_id)
        if any(c['id']==payload.category_id and c['archived_at'] for c in categories_for(connection,company_id)):
            raise HTTPException(409,'Category was archived during analysis. Analyze again.')
        return persist_interpretation(connection,company_id,email_id,payload)


class ReplyRequest(BaseModel):
    model_config = ConfigDict(extra='forbid')
    body: str = Field(min_length=1,max_length=20000)
    request_key: UUID


@router.post('/emails/{email_id}/reply')
def reply(email_id: int,payload: ReplyRequest,user: User):
    if not payload.body.strip():
        raise HTTPException(422,'Please enter a reply.')
    mode = os.getenv('REPLY_MODE','disabled')
    if mode not in ('simulation','n8n'):
        raise HTTPException(503,'Reply delivery is not configured.')
    if mode == 'simulation' and os.getenv('DEMO_MODE') != 'true':
        raise HTTPException(503,'Simulation requires explicit demo mode.')
    with get_db_connection() as connection:
        email = email_for(connection,user['company_id'],email_id)
        if mode == 'n8n' and (email['gmail_message_id'].startswith('demo-') or email['account_address'].endswith('.test')):
            raise HTTPException(422,'This is a sample email. Real replies require an email received by the connected Gmail mailbox.')
        if mode == 'n8n' and str(email['email_account_id'])!=configured_account(connection,user['company_id']):
            raise HTTPException(503,'This email account does not have a connected sending workflow.')
        recipient = parseaddr(email['sender'])[1]
        if '@' not in recipient or '\n' in recipient or '\r' in recipient:
            raise HTTPException(422,'The sender address is not suitable for a reply.')
        row = connection.execute("""INSERT INTO email_replies(company_id,email_id,user_id,request_key,body,recipient,status)
            VALUES (%s,%s,%s,%s,%s,%s,%s) ON CONFLICT(company_id,request_key) DO NOTHING RETURNING *""",
            (user['company_id'],email_id,user['id'],payload.request_key,payload.body,recipient,'simulated' if mode=='simulation' else 'sending')).fetchone()
        if row is None:
            row = connection.execute('SELECT * FROM email_replies WHERE company_id=%s AND request_key=%s', (user['company_id'],payload.request_key)).fetchone()
            if row['email_id']!=email_id or row['body']!=payload.body:
                raise HTTPException(409,'The reply request key was already used.')
            return row
    if mode=='simulation':
        return row
    try:
        delivered = call_workflow('N8N_REPLY_URL', {'request_key':str(payload.request_key), 'email_account_id':email['email_account_id'],
            'account_address':email['account_address'],'gmail_message_id':email['gmail_message_id'],
            'gmail_thread_id':email['gmail_thread_id'],'recipient':recipient,'subject':email['subject'],'body':payload.body})
        if not isinstance(delivered,dict) or not isinstance(delivered.get('message_id'),str) or not delivered['message_id']:
            raise HTTPException(502,'Delivery could not be confirmed.')
    except HTTPException:
        with get_db_connection() as connection:
            connection.execute("UPDATE email_replies SET status='unknown' WHERE id=%s AND company_id=%s", (row['id'],user['company_id']))
        raise HTTPException(502,'Delivery is unconfirmed. Check Gmail Sent before sending again.') from None
    with get_db_connection() as connection:
        return connection.execute("UPDATE email_replies SET status='sent',provider_message_id=%s WHERE id=%s AND company_id=%s RETURNING *", (delivered['message_id'],row['id'],user['company_id'])).fetchone()
