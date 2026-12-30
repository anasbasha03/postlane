"""Start only missing local demo services; never stop unrelated processes."""
from pathlib import Path
import os
import shutil
import socket
import subprocess
import sys
import time
import webbrowser
import json

ROOT=Path(__file__).resolve().parents[1]

def listening(port):
    with socket.socket() as sock:
        sock.settimeout(.3)
        return sock.connect_ex(('127.0.0.1',port))==0

def start():
    product_data=ROOT/'.local/customer-runtime'
    if (product_data/'settings.dpapi').exists():
        subprocess.run([sys.executable,str(ROOT/'local_control.py'),'start' if '--no-browser' in sys.argv else 'open','--data',str(product_data)],check=True)
        return
    if not (ROOT/'.local/demo.env').exists(): raise SystemExit('Run scripts/setup_demo.py first.')
    if not (ROOT/'frontend/dist/index.html').exists(): raise SystemExit('Build frontend first: cd frontend; npm.cmd run build')
    flags=subprocess.CREATE_NO_WINDOW if os.name=='nt' else 0
    env=dict(os.environ,N8N_LISTEN_ADDRESS='127.0.0.1',N8N_DIAGNOSTICS_ENABLED='false',N8N_PERSONALIZATION_ENABLED='false',N8N_PAYLOAD_SIZE_MAX='2')
    state=ROOT/'.local/services.json'
    processes=json.loads(state.read_text()) if state.exists() else {}
    def starting(name):
        pid=processes.get(name)
        if not pid: return False
        # Windows os.kill(pid,0) is not a safe existence probe.
        if os.name=='nt':
            import ctypes
            kernel=ctypes.WinDLL('kernel32',use_last_error=True)
            kernel.OpenProcess.restype=ctypes.c_void_p
            kernel.CloseHandle.argtypes=[ctypes.c_void_p]
            handle=kernel.OpenProcess(0x1000,False,pid)
            if not handle:return False
            kernel.CloseHandle(handle);return True
        try: os.kill(pid,0); return True
        except OSError: return False
    if not listening(5678) and not starting('n8n'):
        executable=shutil.which('n8n.cmd')
        if not executable: raise SystemExit('n8n.cmd not found.')
        with (ROOT/'.local/n8n.log').open('a',encoding='utf-8') as log:
            proc=subprocess.Popen([executable,'start'],cwd=ROOT,env=env,stdout=log,stderr=log,creationflags=flags)
            processes['n8n']=proc.pid
    if not listening(8010) and not starting('api'):
        with (ROOT/'.local/api.log').open('a',encoding='utf-8') as log:
            proc=subprocess.Popen([sys.executable,str(ROOT/'scripts/run_demo.py')],cwd=ROOT,stdout=log,stderr=log,creationflags=flags)
            processes['api']=proc.pid
    state.write_text(json.dumps(processes),encoding='utf-8')
    print('Started missing demo services. n8n may take several minutes on a cold start; do not launch it twice.')
    print('Open http://127.0.0.1:8010/app')
    print('n8n: http://localhost:5678 | Login details: .local/demo-access.json')
    if '--no-browser' not in sys.argv:
        for _ in range(30):
            if listening(8010):
                webbrowser.open('http://127.0.0.1:8010/app')
                break
            time.sleep(1)
        else:
            print('API is still starting. Open the address above once ready; check .local/api.log if it fails.')

if __name__=='__main__': start()
