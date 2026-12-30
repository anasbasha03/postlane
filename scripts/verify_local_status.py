"""Read-only local demo checks; no model calls, sends or business-data writes."""
import argparse
from http.cookiejar import CookieJar
import json
from pathlib import Path
import sys
from urllib.request import HTTPCookieProcessor,Request,build_opener

sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from database import get_db_connection
from installation import ai_processing_paused
from local_config import load_config


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--data',required=True)
    args=parser.parse_args()
    settings=load_config(args.data)
    if settings['DB_NAME']!='email_intelligence_demo' or not ai_processing_paused():
        raise SystemExit('This check requires the paused development demo.')
    origin=settings['APP_ORIGIN']
    opener=build_opener(HTTPCookieProcessor(CookieJar()))
    def request(path,payload=None,csrf=None):
        headers={'Origin':origin,'Content-Type':'application/json'}
        if csrf:headers['X-CSRF-Token']=csrf
        body=json.dumps(payload).encode() if payload is not None else None
        with opener.open(Request(origin+path,data=body,headers=headers),timeout=10) as response:
            content=response.read()
            return json.loads(content) if content else None
    # Consume private login settings in memory only; never print them.
    account=json.loads((Path(__file__).resolve().parents[1]/'.local/demo-access.json').read_text())[0]
    login=request('/auth/login',{'login_name':account['login'],'password':account['password']})
    try:
        status=request('/dashboard/system')
        assert status['ai_processing_paused']
        assert status['n8n']=='online' and status['worker']['alive']
        assert any(a['enabled'] and a['connection_status']=='connected' for a in status['accounts'])
        print('Live status passed: authenticated settings, AI paused, Gmail connected, n8n and worker online.')
        print('Automatic AI cutoff:',status.get('automatic_ai_since'))
        print('Eligible first-attempt queue:',status.get('automatic_ai_pending'))
        with get_db_connection() as c:
            print('Stored emails by company:',c.execute('SELECT company_id,count(*) FROM emails GROUP BY company_id ORDER BY company_id').fetchall())
            print('Processing queue:',c.execute('SELECT kind,status,count(*) FROM processing_jobs GROUP BY kind,status ORDER BY kind,status').fetchall())
            duplicates=c.execute('SELECT count(*) AS n FROM (SELECT 1 FROM emails GROUP BY company_id,email_account_id,gmail_message_id HAVING count(*)>1) duplicate').fetchone()['n']
            assert duplicates==0
            print('Duplicate provider-message records: 0. No business data modified.')
    finally:
        request('/auth/logout',{},login['csrf_token'])


if __name__=='__main__':
    try:main()
    except Exception:raise SystemExit('Local status verification failed. No credentials or provider contents printed.') from None
