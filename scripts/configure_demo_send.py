"""Add only the compose workflow. Run --apply with n8n stopped; no email is sent."""
import argparse
import json
from pathlib import Path
import shutil
import socket
import sqlite3
import subprocess
from uuid import uuid4

ROOT = Path(__file__).resolve().parents[1]
WORKFLOW_ID = 'postlaneCompose1'


def compose_workflow(gmail, header):
    def node(name, kind, parameters, version, credentials=None):
        value = dict(id=str(uuid4()), name=name, type=kind, typeVersion=version,
                     parameters=parameters, position=[0, 0])
        if credentials: value['credentials'] = credentials
        return value
    webhook = node('Webhook', 'n8n-nodes-base.webhook', dict(httpMethod='POST', path='postlane-send',
        authentication='headerAuth', responseMode='lastNode', options={}), 2, header)
    webhook['webhookId'] = str(uuid4())
    profile = node('Verify mailbox', 'n8n-nodes-base.httpRequest', dict(url='https://gmail.googleapis.com/gmail/v1/users/me/profile',
        authentication='predefinedCredentialType', nodeCredentialType='gmailOAuth2', options=dict(timeout=15000)), 4.2, gmail)
    check = node('Check sender', 'n8n-nodes-base.code', dict(jsCode="""const p=$('Webhook').first().json.body;
if(typeof p.account_address!=='string'||String($json.emailAddress).toLowerCase()!==p.account_address.toLowerCase()) throw new Error('Sending mailbox mismatch');
if(!Array.isArray(p.to)||!p.to.length||!Array.isArray(p.cc)||!Array.isArray(p.bcc)||typeof p.subject!=='string'||typeof p.body!=='string') throw new Error('Invalid message');
return [{json:p}];"""), 2)
    send = node('Send in Gmail', 'n8n-nodes-base.gmail', dict(resource='message', operation='send',
        sendTo='={{ $json.to.join(",") }}', subject='={{ $json.subject }}', emailType='text', message='={{ $json.body }}',
        options=dict(ccList='={{ $json.cc.join(",") }}', bccList='={{ $json.bcc.join(",") }}', appendAttribution=False)), 2.2, gmail)
    receipt = node('Delivery receipt', 'n8n-nodes-base.code', dict(jsCode="if(!$json.id) throw new Error('No delivery receipt'); return [{json:{message_id:$json.id}}];"), 2)
    nodes = [webhook, profile, check, send, receipt]
    for i, entry in enumerate(nodes): entry['position'] = [i * 250, 0]
    return dict(id=WORKFLOW_ID, name='Postlane Demo - Send a Message', active=False, nodes=nodes,
        connections={a['name']: dict(main=[[dict(node=b['name'], type='main', index=0)]]) for a,b in zip(nodes,nodes[1:])},
        settings=dict(executionOrder='v1', saveDataErrorExecution='none', saveDataSuccessExecution='none', saveManualExecutions=False, executionTimeout=60))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--apply', action='store_true')
    args = parser.parse_args()
    with sqlite3.connect((Path.home()/'.n8n/database.sqlite').as_uri()+'?mode=ro', uri=True) as db:
        row = db.execute('SELECT nodes FROM workflow_entity WHERE id=?', ('postlaneProfile01',)).fetchone()
    if row is None: raise SystemExit('Existing demo mailbox workflow required.')
    nodes = json.loads(row[0])
    gmail = next(n['credentials'] for n in nodes if n['type']=='n8n-nodes-base.httpRequest')
    header = next(n['credentials'] for n in nodes if n['type']=='n8n-nodes-base.webhook')
    path = ROOT/'.local/n8n-compose-workflow.json'
    path.write_text(json.dumps([compose_workflow(gmail, header)], indent=2), encoding='utf-8')
    print('Prepared compose workflow using existing credential references.', flush=True)
    if args.apply:
        with socket.socket() as sock:
            if sock.connect_ex(('127.0.0.1', 5678)) == 0: raise SystemExit('Stop n8n before importing.')
        executable = shutil.which('n8n.cmd')
        if not executable: raise SystemExit('n8n.cmd is not available.')
        for command in [('import:workflow','--input='+str(path)), ('publish:workflow','--id='+WORKFLOW_ID)]:
            result = subprocess.run([executable,*command], capture_output=True, text=True, timeout=180)
            if result.returncode: raise SystemExit('Compose workflow setup failed; no credential output printed.')
            print(command[0]+' completed.', flush=True)


if __name__ == '__main__': main()
