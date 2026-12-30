"""Authenticated compose delivery, with durable request deduplication."""
import os
import re
from datetime import datetime
from typing import Literal
from uuid import UUID

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from dashboard import User, call_workflow
from database import get_db_connection
from installation import configured_account

router = APIRouter(prefix='/dashboard', tags=['Compose'])
# Accept bare ASCII mailbox addresses. Display names and header syntax are not input.
ADDRESS = re.compile(r"[A-Za-z0-9!#$%&'*+/=?^_`{|}~-]+(?:\.[A-Za-z0-9!#$%&'*+/=?^_`{|}~-]+)*@(?:[A-Za-z0-9](?:[A-Za-z0-9-]{0,61}[A-Za-z0-9])?\.)+[A-Za-z]{2,63}\Z")


class MessageRequest(BaseModel):
    model_config = ConfigDict(extra='forbid')
    request_key: UUID
    to: list[str] = Field(min_length=1, max_length=50)
    cc: list[str] = Field(default_factory=list, max_length=50)
    bcc: list[str] = Field(default_factory=list, max_length=50)
    subject: str = Field(min_length=1, max_length=300)
    body: str = Field(min_length=1, max_length=20000)

    @field_validator('to', 'cc', 'bcc')
    @classmethod
    def addresses(cls, values):
        result = []
        for value in values:
            if '\r' in value or '\n' in value:
                raise ValueError('Use bare email addresses without line breaks.')
            value = value.strip()
            if len(value) > 254 or not ADDRESS.fullmatch(value) or len(value.split('@')[0]) > 64:
                raise ValueError('Enter valid email addresses, without display names.')
            result.append(value)
        return result

    @field_validator('subject')
    @classmethod
    def subject_header(cls, value):
        if not value.strip() or any(ord(c) < 32 or ord(c) == 127 for c in value):
            raise ValueError('Enter a subject without control characters.')
        return value.strip()

    @field_validator('body')
    @classmethod
    def message_body(cls, value):
        if not value.strip() or '\x00' in value:
            raise ValueError('Enter a message.')
        return value

    @model_validator(mode='after')
    def recipients(self):
        all_addresses = self.to + self.cc + self.bcc
        if len(all_addresses) > 50:
            raise ValueError('Use at most 50 recipients in total.')
        if len({a.lower() for a in all_addresses}) != len(all_addresses):
            raise ValueError('List each recipient only once across To, CC and BCC.')
        return self


class SendResult(BaseModel):
    id: int
    request_key: UUID
    status: Literal['sending', 'sent', 'unknown']
    created_at: datetime
    sent_at: datetime | None


def sending_account(connection, company):
    account_id = configured_account(connection, company)
    if os.getenv('REPLY_MODE') != 'n8n' or not os.getenv('N8N_SEND_URL') or not account_id.isdigit():
        return None
    return connection.execute('''SELECT id,email_address FROM email_accounts
        WHERE company_id=%s AND id=%s AND provider='gmail' AND email_address NOT LIKE '%%.test' ''',
        (company, int(account_id))).fetchone()


@router.get('/compose')
def compose_settings(user: User):
    with get_db_connection() as connection:
        account = sending_account(connection, user['company_id'])
    return {'available': account is not None, 'sender': account['email_address'] if account else None}


@router.get('/messages/{request_key}', response_model=SendResult)
def message_status(request_key: UUID, user: User):
    with get_db_connection() as connection:
        row = connection.execute('SELECT * FROM outgoing_messages WHERE company_id=%s AND user_id=%s AND request_key=%s',
            (user['company_id'], user['id'], request_key)).fetchone()
    if not row:
        raise HTTPException(404, 'Message was not found.')
    return row


@router.post('/messages', response_model=SendResult)
def send_message(payload: MessageRequest, user: User):
    with get_db_connection() as connection:
        account = sending_account(connection, user['company_id'])
        if account is None:
            raise HTTPException(503, 'Connect a sending mailbox for this company first.')
        row = connection.execute('''INSERT INTO outgoing_messages
            (company_id,email_account_id,user_id,request_key,to_addresses,cc_addresses,bcc_addresses,subject,body,status)
            VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,'sending')
            ON CONFLICT(company_id,request_key) DO NOTHING RETURNING *''',
            (user['company_id'], account['id'], user['id'], payload.request_key,
             payload.to, payload.cc, payload.bcc, payload.subject, payload.body)).fetchone()
        if row is None:
            row = connection.execute('SELECT * FROM outgoing_messages WHERE company_id=%s AND request_key=%s',
                (user['company_id'], payload.request_key)).fetchone()
            if (row['user_id'], row['email_account_id'], row['to_addresses'], row['cc_addresses'], row['bcc_addresses'], row['subject'], row['body']) != (
                user['id'], account['id'], payload.to, payload.cc, payload.bcc, payload.subject, payload.body):
                raise HTTPException(409, 'This send request was already used for a different message.')
            return row
    # The record is committed BEFORE contacting Gmail. Unknown outcomes are never retried.
    try:
        delivered = call_workflow('N8N_SEND_URL', {
            'request_key': str(payload.request_key), 'account_address': account['email_address'],
            'to': payload.to, 'cc': payload.cc, 'bcc': payload.bcc,
            'subject': payload.subject, 'body': payload.body})
        if not isinstance(delivered, dict) or not isinstance(delivered.get('message_id'), str) or not delivered['message_id']:
            raise HTTPException(502, 'No delivery receipt.')
    except HTTPException:
        with get_db_connection() as connection:
            connection.execute("UPDATE outgoing_messages SET status='unknown' WHERE id=%s AND company_id=%s", (row['id'], user['company_id']))
        raise HTTPException(502, 'Sending could not be confirmed. Check Gmail Sent before composing it again.') from None
    with get_db_connection() as connection:
        return connection.execute('''UPDATE outgoing_messages SET status='sent',provider_message_id=%s,sent_at=CURRENT_TIMESTAMP
            WHERE id=%s AND company_id=%s RETURNING *''', (delivered['message_id'], row['id'], user['company_id'])).fetchone()
