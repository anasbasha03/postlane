"""Start only an isolated setup-test n8n store and verify customer webhook registration."""
import argparse
import json
import os
from pathlib import Path
import subprocess
import sys
import time
from urllib.request import Request,urlopen
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from local_config import load_config
from local_control import child_environment,healthy
from windows_job import ProcessJob


def main():
    parser=argparse.ArgumentParser();parser.add_argument('--data',required=True);parser.add_argument('--port',type=int,default=5688);args=parser.parse_args()
    data=Path(args.data).resolve()
    root=Path(__file__).resolve().parents[1]
    if data.parent!=root/'.local' or not data.name.startswith('n8n_setup_test_'):
        raise SystemExit('Only a generated isolated setup-test store is allowed.')
    settings=load_config(data)
    assert Path(settings['N8N_STORAGE_DIR']).resolve()==data/'n8n'
    port=args.port;os.environ['N8N_PORT']=str(port);base=f'http://127.0.0.1:{port}'
    if healthy(base+'/healthz'):raise SystemExit('Test port is already in use; no process started.')
    job=ProcessJob()
    process=subprocess.Popen([settings['NODE_EXE'],settings['N8N_SCRIPT'],'start'],env=child_environment(data),
                             stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL,creationflags=subprocess.CREATE_NO_WINDOW)
    try:
        job.add(process);deadline=time.time()+300
        while not healthy(base+'/healthz/readiness'):
            if process.poll() is not None:raise RuntimeError('Isolated n8n exited before readiness.')
            if time.time()>deadline:raise RuntimeError('Isolated n8n readiness timed out.')
            time.sleep(3)
        request=Request(base+'/webhook/postlane-gmail',data=b'{"operation":"profile"}',headers={
            'Content-Type':'application/json','X-Workflow-Secret':settings['N8N_WEBHOOK_SECRET']})
        with urlopen(request,timeout=45) as response:body=json.loads(response.read())
        assert body['statusCode']>=400 and body['body']=={}
        print('Fresh n8n runtime passed: readiness, published Gmail bridge and safe unconfigured-credential response.')
    finally:
        job.close();process.wait(timeout=15)
        print('Only the isolated test n8n process tree was stopped.')


if __name__=='__main__':main()
