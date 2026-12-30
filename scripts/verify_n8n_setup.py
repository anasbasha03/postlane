"""Import customer workflows into a separate temporary n8n store, never the demo store."""
import json
import os
from pathlib import Path
import secrets
import sqlite3
import sys
from unittest.mock import patch
from uuid import uuid4
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from local_config import load_config,save_config
from deployment import configure_n8n


def main():
    root=Path(__file__).resolve().parents[1]
    existing=load_config(root/'.local/customer-runtime')
    data=root/'.local'/('n8n_setup_test_'+uuid4().hex[:12])
    settings={'N8N_STORAGE_DIR':str(data/'n8n'),'N8N_SCRIPT':existing['N8N_SCRIPT'],'NODE_EXE':existing['NODE_EXE'],
              'N8N_PORT':'5679','N8N_WEBHOOK_SECRET':secrets.token_urlsafe(40),'N8N_ENCRYPTION_KEY':secrets.token_urlsafe(40)}
    save_config(data,settings)
    with patch('sys.argv',['configure_n8n','--data',str(data)]):configure_n8n.main()
    with sqlite3.connect((data/'n8n/.n8n/database.sqlite').as_uri()+'?mode=ro',uri=True) as c:
        workflows=c.execute('SELECT id,activeVersionId,nodes FROM workflow_entity').fetchall()
        assert len(workflows)==4 and all(w[1] for w in workflows)
        credentials=c.execute('SELECT id,type FROM credentials_entity').fetchall()
        assert {c[1] for c in credentials}=={'gmailOAuth2','anthropicApi','httpHeaderAuth'}
        ids={c[0] for c in credentials}
        for _,_,nodes in workflows:
            assert all(ref['id'] in ids for node in json.loads(nodes) for ref in node.get('credentials',{}).values())
    assert not (data/'credential-import.json').exists()
    print('Fresh n8n setup passed: four published workflows, isolated store, valid placeholder references, temporary credential file removed.')
    print('Isolated setup artifacts retained for inspection:',data)


if __name__=='__main__':main()
