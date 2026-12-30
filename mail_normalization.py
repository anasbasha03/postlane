"""Normalize Gmail full-format payloads without downloading attachments."""
import base64
import re
from datetime import datetime, timezone
from email.header import decode_header, make_header
from email.utils import getaddresses
from html.parser import HTMLParser
from schemas import EmailIngestionRequest


class ReadableHTML(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.text=[]; self.hidden=0; self.links=[]
    def handle_starttag(self,tag,attrs):
        if tag in ('script','style','head'): self.hidden+=1
        if self.hidden: return
        if tag in ('p','div','br','tr','li','h1','h2','h3'): self.text.append('\n')
        if tag == 'a': self.links.append(dict(attrs).get('href',''))
        if tag == 'img' and dict(attrs).get('alt'): self.text.append(dict(attrs)['alt'])
    def handle_endtag(self,tag):
        if tag in ('script','style','head'): self.hidden=max(0,self.hidden-1)
        if not self.hidden and tag == 'a' and self.links:
            href=self.links.pop()
            if href.startswith(('https://','http://')): self.text.append(' '+href+' ')
        if not self.hidden and tag in ('p','div','tr','li'): self.text.append('\n')
    def handle_data(self,data):
        if not self.hidden: self.text.append(data)


def readable_text(text):
    """Display cleanup only: stored original content is never rewritten."""
    if re.search(r'</?(?:html|body|div|p|table|tr|td|a|span|br|img)\b', text, re.I):
        parser=ReadableHTML();parser.feed(text);text=''.join(parser.text)
    text=text.replace('\r\n','\n').replace('\r','\n')
    text=re.sub(r'[ \t]+\n','\n',text)
    return re.sub(r'\n[ \t]*\n(?:[ \t]*\n)+','\n\n',text).strip()


def normalize_gmail(message, account_id):
    part = message.get('payload',{})
    headers = {h['name'].lower():str(make_header(decode_header(h['value']))) for h in part.get('headers',[])}
    plain=[]; html=[]; attachments=[]; inline_images=[]
    def walk(node):
        body=node.get('body',{}); filename=node.get('filename','')
        cid=next((h['value'].strip().strip('<>') for h in node.get('headers',[]) if h['name'].lower()=='content-id'),None)
        if cid and node.get('mimeType','').startswith('image/'):
            inline_images.append(dict(content_id=cid,part_id=node.get('partId','0'),mime_type=node['mimeType'],
                attachment_id=body.get('attachmentId'),size=body.get('size',0)))
        if filename or body.get('attachmentId'):
            attachments.append(dict(filename=filename or 'Unnamed attachment',mime_type=node.get('mimeType','application/octet-stream'),
                size=body.get('size',0),gmail_attachment_id=body.get('attachmentId') or 'part:'+node.get('partId','0')))
            if filename: return
        encoded=body.get('data')
        if encoded and node.get('mimeType') in ('text/plain','text/html'):
            from email.message import Message
            content_type=next((h['value'] for h in node.get('headers',[]) if h['name'].lower()=='content-type'),'text/plain; charset=utf-8')
            mime=Message(); mime['content-type']=content_type
            charset=mime.get_content_charset() or 'utf-8'
            raw=base64.urlsafe_b64decode(encoded+'='*(-len(encoded)%4))
            try: text=raw.decode(charset,errors='replace')
            except LookupError: text=raw.decode('utf-8',errors='replace')
            (plain if node['mimeType']=='text/plain' else html).append(text)
        for child in node.get('parts',[]): walk(child)
    walk(part)
    html_text='\n'.join(html) or None
    text='\n'.join(plain)
    if not text and html_text:
        text=readable_text(html_text)
    labels=message.get('labelIds',[])
    sender=headers.get('from','').strip() or '(sender unavailable)'
    recipients={key:[addr for _,addr in getaddresses([headers.get(key,'')]) if addr] for key in ('to','cc','bcc')}
    return EmailIngestionRequest(email_account_id=account_id,gmail_message_id=message['id'],gmail_thread_id=message['threadId'],
        sender=sender,subject=headers.get('subject',''),body=text,body_html=html_text,
        received_at=datetime.fromtimestamp(int(message['internalDate'])/1000,timezone.utc),provider_labels=labels,
        is_unread='UNREAD' in labels,recipients=recipients,attachments=attachments,
        source_metadata={'headers':part.get('headers',[]),'history_id':message.get('historyId'),'size_estimate':message.get('sizeEstimate'),
                         'provider':'gmail','inline_images':inline_images})
