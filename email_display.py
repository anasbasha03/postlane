"""Tenant-scoped read state and inline images. OAuth stays in the n8n bridge."""
import base64
import binascii
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Query, Response

from authentication import get_session
from database import get_db_connection
from gmail_provider import gmail, ProviderError
from installation import configured_account

router=APIRouter(prefix='/dashboard/emails',tags=['Email display'])
User=Annotated[dict,Depends(get_session)]
MAX_IMAGE_BYTES=3_000_000


def scoped_email(connection, user, email_id, *, lock=False):
    row=connection.execute('''SELECT e.*,a.email_address FROM emails e
        JOIN email_accounts a ON a.id=e.email_account_id AND a.company_id=e.company_id
        WHERE e.id=%s AND e.company_id=%s''' + (' FOR UPDATE OF e' if lock else ''),
        (email_id,user['company_id'])).fetchone()
    if not row: raise HTTPException(404,'Email was not found.')
    return row


def verify_mailbox(connection, company, email):
    if str(email['email_account_id'])!=configured_account(connection,company):
        raise HTTPException(409,'Connect this email account before using Gmail features.')
    try:
        if gmail('profile').get('emailAddress','').lower()!=email['email_address'].lower():
            raise HTTPException(503,'Reconnect the configured Gmail mailbox.')
    except ProviderError:
        raise HTTPException(503,'Gmail is unavailable. Check the mailbox connection.') from None


@router.post('/{email_id}/read')
def mark_read(email_id:int,user:User):
    with get_db_connection() as connection:
        email=scoped_email(connection,user,email_id)
        scope=f"{user['company_id']}:{email['email_account_id']}:{email['gmail_message_id']}"
        connection.execute('SELECT pg_advisory_xact_lock(hashtextextended(%s,0))',(scope,))
        email=scoped_email(connection,user,email_id,lock=True)
        if email['is_unread'] is False: return {'id':email_id,'is_unread':False}
        if not email['gmail_message_id'].startswith('demo-') and not email['provider_deleted']:
            verify_mailbox(connection,user['company_id'],email)
            try:
                result=gmail('mark_read',message_id=email['gmail_message_id'])
                if result.get('id')!=email['gmail_message_id'] or 'UNREAD' in result.get('labelIds',[]):
                    raise HTTPException(502,'Gmail could not confirm the read status. Try opening the message again.')
            except ProviderError:
                raise HTTPException(503,'The email opened, but Gmail could not mark it read. Check the mailbox connection.') from None
        connection.execute('''UPDATE emails SET is_unread=FALSE,
            provider_labels=array_remove(provider_labels,'UNREAD') WHERE company_id=%s AND id=%s''',(user['company_id'],email_id))
    return {'id':email_id,'is_unread':False}


def image_part(node,cid):
    headers=node.get('headers',[])
    content_id=next((h['value'].strip().strip('<>') for h in headers if h['name'].lower()=='content-id'),None)
    if content_id==cid: return node
    for child in node.get('parts',[]):
        found=image_part(child,cid)
        if found:return found
    return None


def raster_type(data):
    if data.startswith(b'\x89PNG\r\n\x1a\n'):return 'image/png'
    if data.startswith(b'\xff\xd8\xff'):return 'image/jpeg'
    if data.startswith((b'GIF87a',b'GIF89a')):return 'image/gif'
    if data.startswith(b'RIFF') and data[8:12]==b'WEBP':return 'image/webp'
    return None


@router.get('/{email_id}/image')
def inline_image(email_id:int,user:User,cid:str=Query(min_length=1,max_length=500)):
    # The client supplies a CID, never a provider URL or an arbitrary attachment ID.
    with get_db_connection() as connection:
        email=scoped_email(connection,user,email_id)
        verify_mailbox(connection,user['company_id'],email)
    try:
        refs=email['source_metadata'].get('inline_images',[])
        ref=next((r for r in refs if r.get('content_id')==cid),None)
        if ref and ref.get('attachment_id'):
            part={'mimeType':ref['mime_type'],'body':{'size':ref['size'],'attachmentId':ref['attachment_id']}}
        else:
            # Older ingested mail has no CID metadata. Read its MIME structure on demand.
            part=image_part(gmail('get',message_id=email['gmail_message_id']).get('payload',{}),cid)
        if not part or part.get('mimeType') not in ('image/png','image/jpeg','image/gif','image/webp'):
            raise HTTPException(404,'Inline image was not found or is not supported.')
        body=part.get('body',{})
        if body.get('size',0)>MAX_IMAGE_BYTES:raise HTTPException(413,'Inline image exceeds the 3 MB display limit.')
        if body.get('attachmentId'):
            body=gmail('attachment',message_id=email['gmail_message_id'],attachment_id=body['attachmentId'])
        encoded=body.get('data','')
        if len(encoded)>4_000_004:raise HTTPException(413,'Inline image exceeds the 3 MB display limit.')
        raw=base64.b64decode(encoded+'='*(-len(encoded)%4),altchars=b'-_',validate=True)
        if len(raw)>MAX_IMAGE_BYTES:raise HTTPException(413,'Inline image exceeds the 3 MB display limit.')
        mime=raster_type(raw)
        if not mime:raise HTTPException(404,'Inline image format is not supported.')
    except ProviderError:
        raise HTTPException(503,'The inline image could not be loaded from Gmail.') from None
    except (ValueError,TypeError,KeyError,binascii.Error):
        raise HTTPException(502,'The inline image could not be displayed.') from None
    return Response(raw,media_type=mime,headers={'Content-Disposition':'inline','Cache-Control':'no-store'})
