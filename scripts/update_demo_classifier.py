"""Update only the existing Postlane classifier. Stop n8n first."""
import json
from pathlib import Path
import shutil
import sqlite3
import subprocess
ROOT=Path(__file__).resolve().parents[1]
db=sqlite3.connect((Path.home()/'.n8n/database.sqlite').as_uri()+'?mode=ro',uri=True)
row=db.execute('SELECT id,name,nodes,connections,settings FROM workflow_entity WHERE id=?',('postlaneClassify1',)).fetchone()
db.close()
if not row: raise SystemExit('Existing demo classifier not found; no changes made.')
workflow=dict(id=row[0],name=row[1],nodes=json.loads(row[2]),connections=json.loads(row[3]),settings=json.loads(row[4]),active=False)
node=next(n for n in workflow['nodes'] if n['name']=='Claude')
node['parameters']['options']['system']=(ROOT/'scripts/classification_prompt.txt').read_text(encoding='utf-8')
node['parameters']['messages']['values'][0]['content']='={{ JSON.stringify({email: $json.body.email, categories: $json.body.categories, conversation: $json.body.conversation}) }}'
path=ROOT/'.local/classifier-update.json'
path.write_text(json.dumps([workflow]),encoding='utf-8')
executable=shutil.which('n8n.cmd')
for args in [('import:workflow','--input='+str(path)),('publish:workflow','--id=postlaneClassify1')]:
    result=subprocess.run([executable,*args],capture_output=True,text=True,timeout=180)
    if result.returncode: raise SystemExit('Classifier update failed; inspect local n8n. No credential output printed.')
print('Only Postlane Demo - Classify updated and published. Restart n8n to load it.')
