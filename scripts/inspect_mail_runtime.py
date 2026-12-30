"""Private-safe diagnostics for model settings and a selected Gmail read update."""
import argparse
import json
from pathlib import Path
import sqlite3
import sys
from http.cookiejar import CookieJar
from urllib.request import build_opener,HTTPCookieProcessor
from urllib.request import Request,urlopen

sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from database import get_db_connection
from local_config import load_config


def main():
    parser=argparse.ArgumentParser();parser.add_argument('--data',required=True)
    parser.add_argument('--check-read',action='store_true')
    parser.add_argument('--verify-api-read',action='store_true');parser.add_argument('--email-id',type=int)
    args=parser.parse_args();settings=load_config(args.data)
    store=Path(settings['N8N_STORAGE_DIR'])/'.n8n/database.sqlite'
    with sqlite3.connect(store.as_uri()+'?mode=ro',uri=True) as connection:
        for wid,nodes in connection.execute("SELECT id,nodes FROM workflow_entity WHERE id IN ('postlaneClassify1','postlaneGmailBridge')"):
            for node in json.loads(nodes):
                if node['name']=='Claude':
                    print('Classifier:',node['parameters']['modelId']['value'],'max_output:',node['parameters']['options'].get('maxTokens'))
                if node['name']=='Gmail API':
                    print('Gmail request:',{key:node['parameters'].get(key) for key in ('method','sendBody','specifyBody','jsonBody')})
        print('Recent classifier executions:',connection.execute("SELECT status,count(*) FROM execution_entity WHERE workflowId='postlaneClassify1' AND startedAt>datetime('now','-1 hour') GROUP BY status").fetchall())
    with get_db_connection() as connection:
        rows=connection.execute('''SELECT e.id,e.company_id,e.gmail_message_id,e.is_unread,length(e.body) AS body_chars
            FROM emails e WHERE e.email_account_id=%s AND (%s::bigint IS NULL OR e.id=%s) ORDER BY e.id DESC''',
            (int(settings['CONNECTED_GMAIL_ACCOUNT_ID']),args.email_id,args.email_id)).fetchall()
        print('Mailbox email metadata:',[{k:v for k,v in row.items() if k!='gmail_message_id'} for row in rows])
        print('Classifier job counts:',connection.execute("SELECT status,count(*) AS jobs,sum(attempts) AS attempts FROM processing_jobs WHERE kind='classify' GROUP BY status").fetchall())
    if args.check_read and rows:
        # This single mutation is only requested for the email the user opened.
        unread=next((r for r in rows if r['is_unread']),None)
        if not unread:return
        request=Request(settings['N8N_GMAIL_URL'],data=json.dumps({'operation':'mark_read','message_id':unread['gmail_message_id']}).encode(),
            headers={'Content-Type':'application/json','X-Workflow-Secret':settings['N8N_WEBHOOK_SECRET']},method='POST')
        with urlopen(request,timeout=45) as response:envelope=json.loads(response.read(1_000_000))
        body=envelope.get('body',{});error=body.get('error',{})
        validation=str(error.get('message','')).lower()
        print('Read update diagnostic:',{'status':envelope.get('statusCode'),'google_error_code':error.get('code'),
            'google_error_status':error.get('status'),'reasons':[e.get('reason') for e in error.get('errors',[])],
            'no_label_changes':'no label' in validation,'invalid_json':'json' in validation,'invalid_id':'invalid id' in validation,
            'confirmed_read':body.get('id')==unread['gmail_message_id'] and 'UNREAD' not in body.get('labelIds',[])})
    if args.verify_api_read and rows:
        if settings['DB_NAME']!='email_intelligence_demo':raise RuntimeError('Private demo verification only')
        account=json.loads((Path(__file__).resolve().parents[1]/'.local/demo-access.json').read_text())[0]
        opener=build_opener(HTTPCookieProcessor(CookieJar()));origin=settings['APP_ORIGIN']
        def api(path,payload=None,csrf=None):
            headers={'Origin':origin,'Content-Type':'application/json'}
            if csrf:headers['X-CSRF-Token']=csrf
            body=json.dumps(payload).encode() if payload is not None else None
            with opener.open(Request(origin+path,data=body,headers=headers),timeout=45) as response:
                content=response.read()
                return json.loads(content) if content else None
        login=api('/auth/login',{'login_name':account['login'],'password':account['password']})
        try:
            email=rows[0];assert login['user']['company_id']==email['company_id']
            result=api(f"/dashboard/emails/{email['id']}/read",{},login['csrf_token'])
            detail=api(f"/dashboard/emails/{email['id']}")
            assert result['is_unread'] is False and detail['email']['is_unread'] is False
            print('Authenticated read endpoint verified: local unread false.')
            from gmail_provider import gmail
            provider=gmail('get',message_id=email['gmail_message_id'])
            assert 'UNREAD' not in provider.get('labelIds',[])
            print('Live Gmail verification: UNREAD label removed; no AI request made.')
        finally:api('/auth/logout',{},login['csrf_token'])


if __name__=='__main__':
    try:main()
    except Exception as error:raise SystemExit('Private-safe diagnostic stopped: '+type(error).__name__) from None
