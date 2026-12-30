"""Read-only AI queue/execution metadata audit; never calls a model or prints mail/secrets."""
import json
import os
from pathlib import Path
import sqlite3
import sys
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from local_config import load_config
from database import get_db_connection


def main():
    data=Path('.local/customer-runtime');load_config(data)
    with get_db_connection() as c:
        queries={
            'mailbox':"SELECT company_id,email_account_id,initial_since,last_success_at,connection_status FROM mailbox_sync WHERE enabled",
            'jobs':"SELECT kind,status,count(*) AS jobs,sum(attempts) AS attempts,min(attempts) AS min_attempts,max(attempts) AS max_attempts FROM processing_jobs GROUP BY kind,status ORDER BY kind,status",
            'failures':"SELECT last_error,count(*) AS jobs,sum(attempts) AS attempts FROM processing_jobs WHERE kind='classify' AND last_error IS NOT NULL GROUP BY last_error ORDER BY jobs DESC",
            'emails':"SELECT company_id,count(*) AS emails,min(received_at),max(received_at) FROM emails GROUP BY company_id ORDER BY company_id",
            'already_interpreted_queue':"SELECT j.status,count(*) AS jobs FROM processing_jobs j JOIN emails e ON e.company_id=j.company_id AND e.email_account_id=j.email_account_id AND e.gmail_message_id=j.provider_message_id JOIN ai_interpretations i ON i.company_id=e.company_id AND i.email_id=e.id WHERE j.kind='classify' GROUP BY j.status ORDER BY j.status",
            'body_sizes':"SELECT count(*) AS emails,avg(length(body))::int AS avg_chars,max(length(body)) AS max_chars FROM emails",
            'html_and_metadata_sizes':"SELECT avg(length(body_html))::int AS avg_html_chars,max(length(body_html)) AS max_html_chars,avg(length(source_metadata::text))::int AS avg_metadata_chars FROM emails",
        }
        for label,query in queries.items():print(label,json.dumps(c.execute(query).fetchall(),default=str))
    store=Path(os.environ['N8N_STORAGE_DIR'])/'.n8n/database.sqlite'
    with sqlite3.connect(store.as_uri()+'?mode=ro',uri=True) as c:
        for wid,name,active,nodes,settings in c.execute('SELECT id,name,active,nodes,settings FROM workflow_entity'):
            nodes=json.loads(nodes)
            print('workflow',json.dumps({'id':wid,'name':name,'active':bool(active),'triggers':[n['type'] for n in nodes if 'trigger' in n['type'].lower() or 'schedule' in n['type'].lower()],
                'ai_nodes':[{'name':n['name'],'type':n['type'],'simplify':n['parameters'].get('simplify'),'model':n['parameters'].get('modelId'),'retryOnFail':n.get('retryOnFail',False)} for n in nodes if 'anthropic' in n['type'].lower()]}))
        print('classifier_executions',json.dumps(c.execute("SELECT status,count(*),min(startedAt),max(startedAt) FROM execution_entity WHERE workflowId='postlaneClassify1' GROUP BY status").fetchall()))


if __name__=='__main__':main()
