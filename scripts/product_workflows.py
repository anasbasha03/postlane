"""Build portable n8n workflows with credential references, never credential values."""
import copy
from pathlib import Path
from uuid import uuid4

DEFAULT_CLASSIFIER_MODEL='claude-haiku-4-5-20251001'
CLASSIFIER_MAX_OUTPUT_TOKENS=1000


def gmail_bridge(gmail, header):
    def node(name, kind, params, version, credentials=None):
        n=dict(id=str(uuid4()),name=name,type=kind,typeVersion=version,parameters=params,position=[0,0])
        if credentials: n['credentials']=credentials
        return n
    webhook=node('Webhook','n8n-nodes-base.webhook',dict(httpMethod='POST',path='postlane-gmail',authentication='headerAuth',responseMode='lastNode',options={}),2,header)
    webhook['webhookId']=str(uuid4())
    prepare=node('Gmail request','n8n-nodes-base.code',dict(jsCode="""const p=$json.body||{};
let path, params={}, method='GET', body={}; const token=p.page_token;
if(token!==undefined&&token!==null&&(typeof token!=='string'||token.length>4000))throw new Error('Invalid page');
switch(p.operation){
case 'profile': path='profile';break;
case 'list': if(!Number.isSafeInteger(p.since)||p.since<0)throw new Error('Invalid start'); path='messages';params={q:`after:${p.since} {in:inbox in:spam}`,includeSpamTrash:true,maxResults:100};break;
case 'history': if(!/^\\d+$/.test(String(p.history_id)))throw new Error('Invalid history');path='history';params={startHistoryId:String(p.history_id),maxResults:100};break;
case 'get': if(!/^[a-zA-Z0-9_-]{1,200}$/.test(p.message_id))throw new Error('Invalid message');path='messages/'+encodeURIComponent(p.message_id);params={format:'full'};break;
case 'mark_read': if(!/^[a-zA-Z0-9_-]{1,200}$/.test(p.message_id))throw new Error('Invalid message');path='messages/'+encodeURIComponent(p.message_id)+'/modify';method='POST';body={removeLabelIds:['UNREAD']};break;
case 'attachment': if(!/^[a-zA-Z0-9_-]{1,200}$/.test(p.message_id)||!/^[a-zA-Z0-9_-]{1,2000}$/.test(p.attachment_id))throw new Error('Invalid image');path='messages/'+encodeURIComponent(p.message_id)+'/attachments/'+encodeURIComponent(p.attachment_id);break;
default: throw new Error('Operation not allowed');}
if(token)params.pageToken=token;
const query=Object.entries(params).map(([k,v])=>encodeURIComponent(k)+'='+encodeURIComponent(v)).join('&');
return [{json:{url:'https://gmail.googleapis.com/gmail/v1/users/me/'+path+(query?'?'+query:''),method,body}}];"""),2)
    route=node('Read update?','n8n-nodes-base.if',dict(conditions=dict(options=dict(caseSensitive=True,typeValidation='strict',version=2),
        conditions=[dict(id=str(uuid4()),leftValue='={{ $json.method }}',rightValue='POST',operator=dict(type='string',operation='equals'))],combinator='and'),options={}),2.2)
    response_options=dict(timeout=30000,response=dict(response=dict(fullResponse=True,neverError=True,responseFormat='json')))
    # n8n's body fields have displayOptions gated on a literal sendBody=True.
    # An expression in that switch hid jsonBody at runtime and sent an empty POST.
    http=node('Gmail API','n8n-nodes-base.httpRequest',dict(url='={{ $json.url }}',method='GET',sendBody=False,
        authentication='predefinedCredentialType',nodeCredentialType='gmailOAuth2',options=response_options),4.2,gmail)
    mark=node('Gmail mark read','n8n-nodes-base.httpRequest',dict(url='={{ $json.url }}',method='POST',sendBody=True,
        contentType='json',specifyBody='json',jsonBody='{"removeLabelIds":["UNREAD"]}',
        authentication='predefinedCredentialType',nodeCredentialType='gmailOAuth2',
        options=dict(timeout=30000,response=dict(response=dict(fullResponse=True,neverError=True,responseFormat='json')))),4.2,gmail)
    http['onError']='continueErrorOutput'
    mark['onError']='continueErrorOutput'
    result=node('Safe result','n8n-nodes-base.code',dict(jsCode="""if($json.error){const text=JSON.stringify($json.error);return [{json:{statusCode:/invalid_grant|unauthorized|authorization|expired|revoked/i.test(text)?401:503,body:{}}}];}return [{json:{statusCode:$json.statusCode||200,body:$json.body||{}}}];"""),2)
    nodes=[webhook,prepare,route,http,mark,result]
    for i,n in enumerate(nodes): n['position']=[i*250,0]
    def edge(name):return [dict(node=name,type='main',index=0)]
    connections={webhook['name']:dict(main=[edge(prepare['name'])]),prepare['name']:dict(main=[edge(route['name'])]),
        route['name']:dict(main=[edge(mark['name']),edge(http['name'])]),
        http['name']:dict(main=[edge(result['name']),edge(result['name'])]),
        mark['name']:dict(main=[edge(result['name']),edge(result['name'])])}
    return dict(id='postlaneGmailBridge',name='Postlane - Gmail durable sync bridge',nodes=nodes,active=False,
        connections=connections,
        settings=dict(executionOrder='v1',saveDataErrorExecution='none',saveDataSuccessExecution='none',saveManualExecutions=False,executionTimeout=60))


def classifier_workflow(gmail_header, anthropic, model=DEFAULT_CLASSIFIER_MODEL):
    webhook=dict(id=str(uuid4()),name='Webhook',type='n8n-nodes-base.webhook',typeVersion=2,webhookId=str(uuid4()),position=[0,0],
        credentials=gmail_header,parameters=dict(httpMethod='POST',path='postlane-classify',authentication='headerAuth',responseMode='lastNode',options={}))
    ai=dict(id=str(uuid4()),name='Claude',type='@n8n/n8n-nodes-langchain.anthropic',typeVersion=1,position=[250,0],credentials=anthropic,
        parameters=dict(resource='text',operation='message',modelId=dict(__rl=True,value=model,mode='id'),messages=dict(values=[dict(role='user',content='={{ JSON.stringify({email: $json.body.email, categories: $json.body.categories, conversation: $json.body.conversation}) }}')]),
        simplify=False,addAttachments=False,options=dict(system=(Path(__file__).parent/'classification_prompt.txt').read_text(encoding='utf-8'),maxTokens=CLASSIFIER_MAX_OUTPUT_TOKENS,temperature=0)))
    ai['onError']='continueErrorOutput'
    ai['retryOnFail']=False
    parse=dict(id=str(uuid4()),name='JSON result',type='n8n-nodes-base.code',typeVersion=2,position=[500,0],parameters=dict(jsCode="""if($json.error){
 const text=JSON.stringify($json.error).toLowerCase();
 const code=/credit|billing|balance/.test(text)?'anthropic_credit':/api.key|authentication|unauthorized|401/.test(text)?'anthropic_credentials':/rate.limit|429/.test(text)?'anthropic_rate_limit':/model|not.found|404/.test(text)?'anthropic_model':'anthropic_unavailable';
 return [{json:{workflow_error:code}}];
}
try{
 if($json.stop_reason==='max_tokens')return [{json:{workflow_error:'ai_output_truncated'}}];
 const text=($json.content||[]).filter(x=>x.type==='text').map(x=>x.text).join('').trim().replace(/^```(?:json)?\\s*/i,'').replace(/\\s*```$/,'');
 const parsed=JSON.parse(text);
 if(!parsed||typeof parsed!=='object'||Array.isArray(parsed))throw new Error('Expected an object');
 if($json.usage&&typeof $json.model==='string')parsed._provider_usage={model:$json.model,input_tokens:$json.usage.input_tokens,output_tokens:$json.usage.output_tokens};
 return [{json:parsed}];
}catch{return [{json:{workflow_error:'invalid_ai_json'}}];}"""))
    return dict(id='postlaneClassify1',name='Postlane - Classify',nodes=[webhook,ai,parse],active=False,
        connections={'Webhook':{'main':[[{'node':'Claude','type':'main','index':0}]]},'Claude':{'main':[[{'node':'JSON result','type':'main','index':0}],[{'node':'JSON result','type':'main','index':0}]]}},
        settings=dict(executionOrder='v1',saveDataErrorExecution='none',saveDataSuccessExecution='none',saveManualExecutions=False,executionTimeout=90))


def reply_workflow(compose):
    reply=copy.deepcopy(compose)
    reply['id']='postlaneReply001'; reply['name']='Postlane - Reply'
    for n in reply['nodes']:
        n['id']=str(uuid4())
        if n['name']=='Webhook': n['parameters']['path']='postlane-reply';n['webhookId']=str(uuid4())
        if n['name']=='Check sender':
            n['parameters']['jsCode']="const p=$('Webhook').first().json.body; if(String($json.emailAddress).toLowerCase()!==String(p.account_address).toLowerCase())throw new Error('Sending mailbox mismatch'); return [{json:p}];"
        if n['name']=='Send in Gmail':
            n['parameters']=dict(resource='message',operation='reply',messageId='={{ $json.gmail_message_id }}',emailType='text',message='={{ $json.body }}',options=dict(replyToSenderOnly=True,appendAttribution=False))
    return reply
