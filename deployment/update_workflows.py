"""Update sync/classifier workflows, preserving credentials and optionally choosing a model."""
import argparse
from datetime import datetime,timezone
import json
import os
from pathlib import Path
import sqlite3
import subprocess
import sys
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from local_config import load_config
from local_control import child_environment
from scripts.product_workflows import gmail_bridge,classifier_workflow


def main():
    parser=argparse.ArgumentParser(description=__doc__);parser.add_argument('--data',required=True)
    parser.add_argument('--model',help='Explicit Claude model ID; omitted preserves the current selection.')
    args=parser.parse_args()
    if args.model and (not args.model.startswith('claude-') or not all(c.isalnum() or c=='-' for c in args.model)):
        raise SystemExit('Use a valid Claude model ID.')
    data=Path(args.data).resolve();load_config(data)
    if (data/'runtime.json').exists(): raise SystemExit('Stop Postlane before updating workflows.')
    store=Path(os.getenv('N8N_STORAGE_DIR',str(data/'n8n')))/'.n8n/database.sqlite'
    with sqlite3.connect(store.as_uri()+'?mode=ro',uri=True) as c:
        originals=[{'id':row[0],'name':row[1],'nodes':json.loads(row[2]),'connections':json.loads(row[3]),'settings':json.loads(row[4])} for row in c.execute(
            "SELECT id,name,nodes,connections,settings FROM workflow_entity WHERE id IN ('postlaneGmailBridge','postlaneClassify1')")]
    if len(originals)!=2: raise SystemExit('Expected existing Postlane sync and classifier workflows; inspect before updating.')
    bridge=next(w for w in originals if w['id']=='postlaneGmailBridge')
    classifier=next(w for w in originals if w['id']=='postlaneClassify1')
    gmail=next(n['credentials'] for n in bridge['nodes'] if n['name']=='Gmail API')
    header=next(n['credentials'] for n in bridge['nodes'] if n['name']=='Webhook')
    ai=next(n for n in classifier['nodes'] if n['name']=='Claude')
    model=args.model or ai['parameters']['modelId']['value']
    stamp=datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%SZ')
    backup=data/('workflow-metadata-'+stamp+'.json')
    backup.write_text(json.dumps(originals,indent=2),encoding='utf-8')
    workflows=[gmail_bridge(gmail,header),classifier_workflow(header,ai['credentials'],model)]
    update=data/('workflow-update-'+stamp+'.json')
    update.write_text(json.dumps(workflows,indent=2),encoding='utf-8')
    root=Path(__file__).resolve().parents[1]
    command=[os.getenv('NODE_EXE','node'),os.getenv('N8N_SCRIPT',str(root/'runtime/node_modules/n8n/bin/n8n'))]
    env=child_environment(data)
    for operation in [('import:workflow','--input='+str(update)),*[('publish:workflow','--id='+w['id']) for w in workflows]]:
        result=subprocess.run(command+list(operation),env=env,capture_output=True,timeout=300,creationflags=subprocess.CREATE_NO_WINDOW)
        if result.returncode: raise SystemExit('Workflow update failed. Previous metadata retained; inspect local n8n before restart.')
        print(operation[0]+' completed.',flush=True)
    print('Sync/classifier updated. Credential references preserved. Classifier model:',model)


if __name__=='__main__':main()
