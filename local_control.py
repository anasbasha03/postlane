"""Customer launcher and supervisor. Uses owned child handles, never guessed PIDs."""
import argparse
import json
import logging
import os
from pathlib import Path
import subprocess
import sys
import time
import webbrowser
from urllib.request import urlopen
from local_config import load_config

ROOT=Path(__file__).resolve().parent
FLAGS=subprocess.CREATE_NO_WINDOW if os.name=='nt' else 0


def healthy(url):
    try:
        with urlopen(url,timeout=2) as response: return response.status==200
    except Exception: return False


def child_environment(data):
    return dict(os.environ,N8N_USER_FOLDER=os.getenv('N8N_STORAGE_DIR',str(data/'n8n')),N8N_LISTEN_ADDRESS='127.0.0.1',
        N8N_PORT=os.getenv('N8N_PORT','5678'),N8N_DIAGNOSTICS_ENABLED='false',N8N_PERSONALIZATION_ENABLED='false',
        N8N_RUNNERS_BROKER_PORT=str(int(os.getenv('N8N_PORT','5678'))+1),
        N8N_VERSION_NOTIFICATIONS_ENABLED='false',N8N_TEMPLATES_ENABLED='false',N8N_PUBLIC_API_DISABLED='true',
        N8N_COMMUNITY_PACKAGES_ENABLED='false',N8N_LICENSE_AUTO_RENEW_ENABLED='false',
        N8N_DISABLED_MODULES='mcp-registry,community-packages,instance-ai,agents,agent-evals,workflow-builder,quick-connect',
        N8N_RUNNERS_GRANT_TOKEN_TTL='180',
        EXECUTIONS_DATA_SAVE_ON_ERROR='none',EXECUTIONS_DATA_SAVE_ON_SUCCESS='none',EXECUTIONS_DATA_SAVE_MANUAL_EXECUTIONS='false')


def terminate_owned(process):
    if process.poll() is None:
        if os.name=='nt': subprocess.run(['taskkill','/PID',str(process.pid),'/T','/F'],stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL,creationflags=FLAGS)
        else: process.terminate()
        try: process.wait(timeout=15)
        except subprocess.TimeoutExpired: process.kill()


def supervise(data):
    import msvcrt
    from runtime_logging import configure_logs
    configure_logs(data/'logs','supervisor')
    log=logging.getLogger('postlane.supervisor')
    lock=(data/'supervisor.lock').open('a+b')
    lock.seek(0);lock.write(b'1');lock.flush();lock.seek(0)
    try: msvcrt.locking(lock.fileno(),msvcrt.LK_NBLCK,1)
    except OSError: lock.close();return
    stop=data/'stop.request'; stop.unlink(missing_ok=True)
    env=child_environment(data)
    from windows_job import ProcessJob
    owned_job=ProcessJob()
    commands={
        'n8n':[sys.executable,str(ROOT/'scripts/run_n8n.py')],
        'api':[sys.executable,str(ROOT/'local_control.py'),'api','--data',str(data)],
        'worker':[sys.executable,str(ROOT/'scripts/run_worker.py')],
    }
    children={}; failures={name:0 for name in commands}; next_start={name:0 for name in commands}
    state=data/'runtime.json'
    try:
        while not stop.exists():
            state.write_text(json.dumps({'heartbeat':time.time(),'pid':os.getpid(),'children':{k:v.pid for k,v in children.items()},'restart_counts':failures}),encoding='utf-8')
            for name,command in commands.items():
                process=children.get(name)
                if process and process.poll() is None: continue
                if process:
                    failures[name]+=1; next_start[name]=time.time()+min(300,5*2**min(failures[name],6))
                    log.error('component_stopped',extra={'component':name,'code':process.returncode});del children[name]
                if time.time()<next_start[name]: continue
                if name=='worker' and not healthy(os.getenv('N8N_HEALTH_URL','http://127.0.0.1:5678/healthz/readiness')): continue
                # Never collect raw provider/process logs which can include message content.
                children[name]=subprocess.Popen(command,cwd=ROOT,env=env,stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL,creationflags=FLAGS)
                owned_job.add(children[name])
                log.info('component_started',extra={'component':name})
            time.sleep(2)
    finally:
        for process in reversed(list(children.values())): terminate_owned(process)
        state.unlink(missing_ok=True);stop.unlink(missing_ok=True)
        lock.close()
        owned_job.close()
        log.info('installation_stopped')


def start(data):
    subprocess.Popen([sys.executable,str(ROOT/'local_control.py'),'supervise','--data',str(data)],cwd=ROOT,
        stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL,creationflags=FLAGS)


def stop(data):
    (data/'stop.request').touch()
    deadline=time.time()+45
    while (data/'runtime.json').exists() and time.time()<deadline: time.sleep(1)
    if (data/'runtime.json').exists(): raise RuntimeError('Supervisor did not stop. Inspect Windows Task Manager before maintenance.')


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('command',choices=['start','stop','restart','open','status','supervise','api','worker','migrate'])
    parser.add_argument('--data',required=True)
    args=parser.parse_args(); data=Path(args.data).resolve(); load_config(data)
    from installation import validate_runtime
    validate_runtime()
    if args.command in ('start','supervise'):
        if args.command=='start': start(data)
        else: supervise(data)
    elif args.command=='stop': stop(data)
    elif args.command=='restart': stop(data);start(data)
    elif args.command=='open':
        start(data)
        deadline=time.time()+45
        while not healthy(os.environ['APP_ORIGIN']+'/health/ready') and time.time()<deadline: time.sleep(1)
        webbrowser.open(os.environ['APP_ORIGIN']+'/app')
    elif args.command=='status':
        print(json.dumps({'backend':healthy(os.environ['APP_ORIGIN']+'/health/ready'),'n8n':healthy(os.environ['N8N_HEALTH_URL']),'supervisor_state':(data/'runtime.json').exists()}))
    elif args.command=='migrate':
        from database import get_db_connection
        from migrations import migrate
        with get_db_connection() as c: migrate(c)
        print('Migrations complete.')
    elif args.command=='worker':
        from scripts.run_worker import main as worker
        worker()
    else:
        import uvicorn
        from runtime_logging import configure_logs
        configure_logs(data/'logs')
        uvicorn.run('main:app',host=os.getenv('APP_HOST','127.0.0.1'),port=int(os.getenv('APP_PORT','8010')),
            access_log=False,log_level='warning',ssl_certfile=os.getenv('SSL_CERTFILE'),ssl_keyfile=os.getenv('SSL_KEYFILE'))


if __name__=='__main__': main()
