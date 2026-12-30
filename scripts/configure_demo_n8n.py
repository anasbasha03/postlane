"""Create dedicated demo workflows using credential references, never exported keys.

Run only while n8n is stopped. Existing workflows are not replaced.
Generated credential imports live briefly in ignored .local then are removed.
"""
import json
import os
from pathlib import Path
import shutil
import sqlite3
import subprocess
import sys
from uuid import uuid4
from dotenv import dotenv_values
from demo_ingestion_scope import inbox_query
from configure_demo_send import compose_workflow

ROOT=Path(__file__).resolve().parents[1]
LOCAL=ROOT/'.local'
SETTINGS=dotenv_values(LOCAL/'demo.env')

def node(name,kind,parameters,credentials=None,version=1):
    result=dict(id=str(uuid4()),name=name,type=kind,typeVersion=version,position=[0,0],parameters=parameters)
    if credentials: result['credentials']=credentials
    if kind=='n8n-nodes-base.webhook': result['webhookId']=str(uuid4())
    return result

def main():
    # Read metadata only, not encrypted credential data or the n8n encryption key.
    db=sqlite3.connect((Path.home()/'.n8n/database.sqlite').as_uri()+'?mode=ro',uri=True)
    def credential(name,kind):
        row=db.execute('SELECT id FROM credentials_entity WHERE name=? AND type=?',(name,kind)).fetchone()
        if not row: raise SystemExit(f'Connect {name} in n8n before setup.')
        return {kind:dict(id=row[0],name=name)}
    gmail=credential('Gmail account','gmailOAuth2')
    anthropic=credential('Anthropic account','anthropicApi')
    db.close()
    header=dict(httpHeaderAuth=dict(id='postlaneWebhook01',name='Postlane demo webhook'))
    api_header=dict(httpHeaderAuth=dict(id='postlaneApiToken1',name='Postlane demo API token'))
    imported=[dict(id='postlaneWebhook01',name='Postlane demo webhook',type='httpHeaderAuth',data=dict(name='X-Workflow-Secret',value=SETTINGS['N8N_WEBHOOK_SECRET'])),
              dict(id='postlaneApiToken1',name='Postlane demo API token',type='httpHeaderAuth',data=dict(name='Authorization',value='Bearer '+SETTINGS['DEMO_AUTOMATION_TOKEN']))]
    def webhook(path):
        return node('Webhook','n8n-nodes-base.webhook',dict(httpMethod='POST',path=path,authentication='headerAuth',responseMode='lastNode',options={}),header,2)
    def http(name,url,**extra):
        return node(name,'n8n-nodes-base.httpRequest',dict(url=url,options=dict(timeout=60000),**extra),version=4.2)
    def workflow(id,name,nodes):
        for i,n in enumerate(nodes): n['position']=[i*250,0]
        return dict(id=id,name='Postlane Demo - '+name,nodes=nodes,connections={a['name']:dict(main=[[dict(node=b['name'],type='main',index=0)]]) for a,b in zip(nodes,nodes[1:])},active=True,settings=dict(executionOrder='v1',saveDataErrorExecution='none',saveDataSuccessExecution='none',saveManualExecutions=False,executionTimeout=120))
    prompt=(ROOT/'scripts/classification_prompt.txt').read_text(encoding='utf-8')
    ai=node('Claude','@n8n/n8n-nodes-langchain.anthropic',dict(resource='text',operation='message',modelId=dict(__rl=True,value='claude-sonnet-4-5-20250929',mode='id'),messages=dict(values=[dict(role='user',content='={{ JSON.stringify({email: $json.body.email, categories: $json.body.categories, conversation: $json.body.conversation}) }}')]),simplify=True,options=dict(system=prompt,maxTokens=1500,temperature=0)),anthropic)
    parse=node('Validated JSON','n8n-nodes-base.code',dict(jsCode="let text=($json.content||[]).filter(x=>x.type==='text').map(x=>x.text).join('').trim(); if(text.startsWith('```')) text=text.replace(/^```(?:json)?\\s*/i,'').replace(/\\s*```$/,''); let value; try{value=JSON.parse(text);}catch{throw new Error('Classifier returned invalid JSON');} if(!value||Array.isArray(value)||typeof value!=='object') throw new Error('Invalid model output'); return [{json:value}];"),version=2)
    profile=http('Mailbox profile','https://gmail.googleapis.com/gmail/v1/users/me/profile',authentication='predefinedCredentialType',nodeCredentialType='gmailOAuth2')
    profile['credentials']=gmail
    workflows=[workflow('postlaneClassify1','Classify',[webhook('postlane-classify'),ai,parse]),workflow('postlaneProfile01','Mailbox status',[webhook('postlane-profile'),profile])]
    reply=node('Reply in Gmail','n8n-nodes-base.gmail',dict(resource='message',operation='reply',messageId='={{ $json.body.gmail_message_id }}',emailType='text',message='={{ $json.body.body }}',options=dict(replyToSenderOnly=True,appendAttribution=False)),gmail,2.2)
    reply_result=node('Delivery receipt','n8n-nodes-base.code',dict(jsCode="if(!$json.id)throw new Error('No delivery receipt'); return [{json:{message_id:$json.id}}];"),version=2)
    workflows.append(workflow('postlaneReply001','Reply',[webhook('postlane-reply'),reply,reply_result]))
    # Only a self-addressed, fixed synthetic email can be sent by this helper.
    send=node('Send demo to self','n8n-nodes-base.gmail',dict(resource='message',operation='send',sendTo='={{ $json.emailAddress }}',subject='Postlane Demo - Hotel reservation confirmed - Goa',emailType='text',message='This is a synthetic Postlane demonstration email. Reservation confirmed: Marigold Goa, booking DEMO-4821, guest Rahul Mehta, two rooms for four adults, check-in 12 December 2026, check-out 15 December 2026. Please confirm airport pickup. No real booking exists.',options=dict(appendAttribution=False)),gmail,2.2)
    workflows.append(workflow('postlaneSelfTest1','Send self test',[webhook('postlane-test-mail'),dict(profile,id=str(uuid4())),send]))
    normalize=node('Normalize','n8n-nodes-base.code',dict(jsCode=r'''return $input.all().map(item=>{const e=item.json; const h=n=>{const headers=e.headers||{}; const k=Object.keys(headers).find(k=>k.toLowerCase()===n); const v=(k?headers[k]:null)||e.payload?.headers?.find(h=>h.name.toLowerCase()===n)?.value||''; return String(v).replace(new RegExp('^'+n+':\\s*','i'),'').trim();}; const sender=h('from')||e.from?.text; const date=e.internalDate?new Date(Number(e.internalDate)):new Date(e.date||h('date')); if(!e.id||!e.threadId||!sender||isNaN(date.getTime()))throw new Error('Email normalization failed'); return {json:{email_account_id:1,gmail_message_id:e.id,gmail_thread_id:e.threadId,sender,subject:e.subject||h('subject'),body:e.text??e.html??'',received_at:date.toISOString()}};});'''),version=2)
    ingest=http('Ingest','http://127.0.0.1:8010/emails/ingest',method='POST',authentication='genericCredentialType',genericAuthType='httpHeaderAuth',sendBody=True,specifyBody='json',jsonBody='={{ $json }}')
    ingest['credentials']=api_header
    classify=http('Classify stored email',"={{ 'http://127.0.0.1:8010/workflow/emails/' + $json.email_id + '/classify' }}",method='POST',authentication='genericCredentialType',genericAuthType='httpHeaderAuth')
    classify['credentials']=api_header
    trigger=node('Gmail Trigger','n8n-nodes-base.gmailTrigger',dict(pollTimes=dict(item=[dict(mode='everyMinute')]),simple=False,filters=dict(q=inbox_query()),options=dict(downloadAttachments=False)),gmail,1.4)
    workflows.append(workflow('postlaneIncoming1','Incoming Gmail',[trigger,normalize,ingest,classify]))
    recent=node('Recent demo mail','n8n-nodes-base.gmail',dict(resource='message',operation='getAll',returnAll=False,limit=10,simple=False,filters=dict(q=inbox_query()),options=dict(downloadAttachments=False)),gmail,2.2)
    sync_webhook = webhook('postlane-sync')
    sync_webhook['parameters']['responseData'] = 'allEntries'
    workflows.append(workflow('postlaneSync0001','Sync demo mail',[sync_webhook,recent,dict(normalize,id=str(uuid4())),dict(ingest,id=str(uuid4())),dict(classify,id=str(uuid4()))]))
    credential_file=LOCAL/'n8n-credential-import.json'
    workflows_file=LOCAL/'n8n-demo-workflows.json'
    workflows.append(compose_workflow(gmail, header))
    credential_file.write_text(json.dumps(imported),encoding='utf-8')
    workflows_file.write_text(json.dumps(workflows,indent=2),encoding='utf-8')
    executable=shutil.which('n8n.cmd')
    if not executable: raise SystemExit('n8n.cmd not found.')
    try:
        for command,path,args in [('import:credentials',credential_file,[]),('import:workflow',workflows_file,[])]:
            result=subprocess.run([executable,command,'--input='+str(path),*args],capture_output=True,text=True,timeout=180)
            if result.returncode: raise SystemExit(command+' failed. Inspect n8n locally; no secret output was printed.')
            print(command+' completed.')
        for workflow_data in workflows:
            result=subprocess.run([executable,'publish:workflow','--id='+workflow_data['id']],capture_output=True,text=True,timeout=90)
            if result.returncode: raise SystemExit('Could not publish '+workflow_data['name'])
            print(workflow_data['name']+' published.')
    finally:
        credential_file.unlink(missing_ok=True)
    print('Only Postlane Demo workflows imported. Existing workflow IDs were not targeted.')

if __name__=='__main__': main()
