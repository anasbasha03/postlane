"""Live demo operations. Credentials remain in local config and n8n.

connect: verify authorized Gmail and bind only the demo email account.
send-test: send one fixed synthetic message to that same mailbox (not customers).
sync: ingest at most 10 inbox messages within the configured demo scope.
"""
import json
import os
from pathlib import Path
import sys
from urllib.request import Request,urlopen
from urllib.error import URLError
ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
from dotenv import load_dotenv,set_key
load_dotenv(ROOT/'.env')
load_dotenv(ROOT/'.local/demo.env',override=True)

def call(path):
    request=Request('http://127.0.0.1:5678/webhook/'+path,data=b'{}',headers={'Content-Type':'application/json','X-Workflow-Secret':os.environ['N8N_WEBHOOK_SECRET']})
    with urlopen(request,timeout=120) as response:
        body = response.read()
        return json.loads(body) if body.strip() else None

def main():
    if os.getenv('DB_NAME')!='email_intelligence_demo': raise SystemExit('Demo database required.')
    operation=sys.argv[1] if len(sys.argv)>1 else 'connect'
    if operation=='connect':
        profile=call('postlane-profile')
        address=profile.get('emailAddress')
        if not isinstance(address,str) or '@' not in address: raise SystemExit('Mailbox verification failed.')
        from database import get_db_connection
        with get_db_connection() as connection:
            row=connection.execute("SELECT id,email_address FROM email_accounts WHERE company_id=(SELECT id FROM companies WHERE name='Olive Trails') ORDER BY id LIMIT 1").fetchone()
            if not row: raise SystemExit('Demo email account not found.')
            if row['email_address'] not in ('demo1@example.test',address): raise SystemExit('Demo account already bound to another mailbox; no change made.')
            connection.execute('UPDATE email_accounts SET email_address=%s WHERE id=%s',(address,row['id']))
        set_key(str(ROOT/'.local/demo.env'),'CONNECTED_GMAIL_ACCOUNT_ID',str(row['id']))
        print('Authorized Gmail verified and bound to the separate demo database. Restart demo API to enable replies.')
    elif operation=='send-test':
        result=call('postlane-test-mail')
        if not result.get('id'): raise SystemExit('Test delivery was not confirmed. Check Gmail Sent; do not retry blindly.')
        (ROOT/'.local/last-test-mail.json').write_text(json.dumps({'gmail_message_id':result['id']}),encoding='utf-8')
        print('One synthetic reservation email sent to the connected mailbox itself. No customer was contacted.')
    elif operation=='sync':
        call('postlane-sync')
        print('Configured inbox sync completed. Refresh your dashboard; no matching mail means no new rows.')
    else: raise SystemExit('Choose connect, send-test or sync.')

if __name__=='__main__':
    try: main()
    except (URLError,TimeoutError,ValueError): raise SystemExit('n8n could not complete this operation. Inspect the workflow in n8n; no credentials were printed.')
