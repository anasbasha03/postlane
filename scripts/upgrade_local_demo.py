"""Upgrade only the existing demo database/workflows; preserve mailbox scope and credentials."""
import json
import os
from pathlib import Path
import shutil
import socket
import sqlite3
import subprocess
import sys
from datetime import datetime,timezone
ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
from dotenv import load_dotenv
load_dotenv(ROOT/'.env');load_dotenv(ROOT/'.local/demo.env',override=True)
from database import get_db_connection
from migrations import migrate
from deployment.backup import create_backup
from local_config import save_config
from scripts.product_workflows import gmail_bridge,classifier_workflow


def main():
    if os.getenv('DB_NAME')!='email_intelligence_demo':raise SystemExit('Demo database required.')
    for port in (5678,8010):
        with socket.socket() as sock:
            if sock.connect_ex(('127.0.0.1',port))==0:raise SystemExit('Stop the known demo services before upgrading.')
    settings={k:os.environ[k] for k in ('DB_HOST','DB_PORT','DB_NAME','DB_USER','DB_PASSWORD','AUTH_MODE','APP_ENV','APP_ORIGIN','DEMO_MODE','REPLY_MODE','N8N_CLASSIFY_URL','N8N_REPLY_URL','N8N_SEND_URL','N8N_WEBHOOK_SECRET','CONNECTED_GMAIL_ACCOUNT_ID')}
    settings['PG_BIN']=str(Path(shutil.which('pg_dump.exe')).parent)
    backup=create_backup(settings,ROOT/'.local/backups')
    print('Database backup completed:',backup,flush=True)
    with get_db_connection() as c:
        before=c.execute('SELECT count(*) n FROM emails').fetchone()['n']
        migrate(c)
        account=c.execute('SELECT id,company_id FROM email_accounts WHERE id=%s',(int(settings['CONNECTED_GMAIL_ACCOUNT_ID']),)).fetchone()
        scope=ROOT/'.local/mail-ingestion.json'
        since=datetime.fromtimestamp(json.loads(scope.read_text())['after_epoch'],timezone.utc) if scope.exists() else datetime.now(timezone.utc)
        c.execute('''INSERT INTO mailbox_sync(company_id,email_account_id,initial_since,enabled) VALUES (%s,%s,%s,TRUE)
            ON CONFLICT(email_account_id) DO NOTHING''',(account['company_id'],account['id'],since))
        c.execute('''INSERT INTO local_settings(company_id,sending_account_id) VALUES (%s,%s) ON CONFLICT(company_id) DO NOTHING''',(account['company_id'],account['id']))
        print('Demo migration complete; email count:',before,c.execute('SELECT count(*) n FROM emails').fetchone()['n'],flush=True)
    with sqlite3.connect((Path.home()/'.n8n/database.sqlite').as_uri()+'?mode=ro',uri=True) as db:
        originals=[]
        for wid in ('postlaneIncoming1','postlaneSync0001','postlaneProfile01','postlaneClassify1'):
            row=db.execute('SELECT id,name,nodes,connections,settings,staticData FROM workflow_entity WHERE id=?',(wid,)).fetchone()
            originals.append(dict(id=row[0],name=row[1],nodes=json.loads(row[2]),connections=json.loads(row[3]),settings=json.loads(row[4]),staticData=json.loads(row[5]) if row[5] else None))
    (backup/'previous-workflows.json').write_text(json.dumps(originals,indent=2),encoding='utf-8')
    profile=next(w for w in originals if w['id']=='postlaneProfile01')
    gmail=next(n['credentials'] for n in profile['nodes'] if n['type']=='n8n-nodes-base.httpRequest')
    header=next(n['credentials'] for n in profile['nodes'] if n['type']=='n8n-nodes-base.webhook')
    ai=next(n['credentials'] for w in originals if w['id']=='postlaneClassify1' for n in w['nodes'] if n['name']=='Claude')
    workflows=[gmail_bridge(gmail,header),classifier_workflow(header,ai)]
    path=ROOT/'.local/product-workflows.json';path.write_text(json.dumps(workflows,indent=2),encoding='utf-8')
    executable=shutil.which('n8n.cmd')
    commands=[('import:workflow','--input='+str(path)),*[('publish:workflow','--id='+w['id']) for w in workflows],
              ('unpublish:workflow','--id=postlaneIncoming1'),('unpublish:workflow','--id=postlaneSync0001')]
    for command in commands:
        result=subprocess.run([executable,*command],capture_output=True,text=True,timeout=240)
        if result.returncode:raise SystemExit('Workflow update failed. No secrets printed. Restore saved workflows if required.')
        print(command[0]+' completed.',flush=True)
    settings.update(N8N_GMAIL_URL='http://127.0.0.1:5678/webhook/postlane-gmail',N8N_HEALTH_URL='http://127.0.0.1:5678/healthz/readiness',
        N8N_EDITOR_URL='http://localhost:5678',N8N_STORAGE_DIR=str(Path.home()),N8N_SCRIPT=str(Path(executable).parent/'node_modules/n8n/bin/n8n'),
        NODE_EXE=shutil.which('node'),APP_PORT='8010',APP_HOST='127.0.0.1',N8N_PORT='5678',BACKUP_DIR=str(ROOT/'.local/backups'))
    data=ROOT/'.local/customer-runtime'
    save_config(data,settings)
    print('Protected runtime configuration ready. Existing Start Demo now launches the supervised API, n8n and durable sync worker.')


if __name__=='__main__':main()
