"""Provision a dedicated customer n8n store, including editable credential placeholders."""
import argparse
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from local_config import load_config
from local_control import child_environment
from scripts.product_workflows import gmail_bridge,classifier_workflow,reply_workflow
from scripts.configure_demo_send import compose_workflow


def main():
    parser=argparse.ArgumentParser();parser.add_argument('--data',required=True);args=parser.parse_args()
    data=Path(args.data).resolve();load_config(data)
    root=Path(__file__).resolve().parents[1]
    env=child_environment(data)
    gmail={'gmailOAuth2':{'id':'postlaneGmailLocal','name':'Postlane Gmail'}}
    anthropic={'anthropicApi':{'id':'postlaneClaudeLocal','name':'Postlane Anthropic'}}
    header={'httpHeaderAuth':{'id':'postlaneWebhook01','name':'Postlane internal webhook'}}
    compose=compose_workflow(gmail,header)
    workflows=[gmail_bridge(gmail,header),classifier_workflow(header,anthropic),compose,reply_workflow(compose)]
    credentials=[{'id':'postlaneGmailLocal','name':'Postlane Gmail','type':'gmailOAuth2','data':{}},
        {'id':'postlaneClaudeLocal','name':'Postlane Anthropic','type':'anthropicApi','data':{}},
        {'id':'postlaneWebhook01','name':'Postlane internal webhook','type':'httpHeaderAuth','data':{'name':'X-Workflow-Secret','value':os.environ['N8N_WEBHOOK_SECRET']}}]
    credential_file=data/'credential-import.json'; workflow_file=data/'workflow-import.json'
    if (data/'n8n/.n8n/database.sqlite').exists(): raise SystemExit('n8n store already exists. Import workflow-only updates to preserve credentials.')
    credential_file.write_text(json.dumps(credentials),encoding='utf-8');workflow_file.write_text(json.dumps(workflows),encoding='utf-8')
    command=[os.getenv('NODE_EXE') or shutil.which('node'),os.getenv('N8N_SCRIPT',str(root/'runtime/node_modules/n8n/bin/n8n'))]
    try:
        for args in [('import:credentials','--input='+str(credential_file)),('import:workflow','--input='+str(workflow_file)),*[('publish:workflow','--id='+w['id']) for w in workflows]]:
            result=subprocess.run(command+list(args),env=env,capture_output=True,text=True,timeout=240,creationflags=subprocess.CREATE_NO_WINDOW)
            if result.returncode: raise SystemExit('n8n configuration failed. No credentials were printed.')
            print(args[0]+' complete.',flush=True)
    finally: credential_file.unlink(missing_ok=True)
    print('Set up the local n8n owner account, then edit Postlane Gmail and Postlane Anthropic credentials in n8n.')


if __name__=='__main__': main()
