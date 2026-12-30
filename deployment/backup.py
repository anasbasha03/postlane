"""Timestamped PostgreSQL and local configuration backups; never overwrite."""
import argparse
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import shutil
import sqlite3
import subprocess
import sys
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from local_config import load_config


def create_backup(settings, destination, data=None):
    target=Path(destination)/datetime.now(timezone.utc).strftime('postlane-%Y%m%dT%H%M%S%fZ')
    target.mkdir(parents=True,exist_ok=False)
    if os.name=='nt':
        identity=subprocess.run(['whoami'],capture_output=True,text=True,check=True).stdout.strip()
        permissions=subprocess.run(['icacls',str(target),'/inheritance:r','/grant:r',identity+':(OI)(CI)F','*S-1-5-18:(OI)(CI)F'],capture_output=True)
        if permissions.returncode: raise RuntimeError('Cannot protect backup directory permissions. Backup stopped.')
    command=[str(Path(settings['PG_BIN'])/'pg_dump.exe'),'-Fc','--no-owner','--no-acl','-h',settings['DB_HOST'],'-p',str(settings['DB_PORT']),
        '-U',settings['DB_USER'],'-d',settings['DB_NAME'],'-f',str(target/'database.dump')]
    result=subprocess.run(command,env=dict(os.environ,PGPASSWORD=settings['DB_PASSWORD']),capture_output=True,timeout=600)
    if result.returncode: raise RuntimeError('Database backup failed. Partial backup is not marked complete.')
    # Whitelist portable settings. Never export keys, tokens or database passwords as JSON.
    portable={k:settings[k] for k in ('DB_NAME','DB_HOST','DB_PORT','APP_PORT','APP_ORIGIN','LOCAL_COMPANY_ID') if k in settings}
    (target/'configuration.json').write_text(json.dumps(portable,indent=2),encoding='utf-8')
    if data:
        data=Path(data)
        shutil.copy2(data/'settings.dpapi',target/'settings.dpapi')
        store=data/'n8n/.n8n/database.sqlite'
        if store.exists():
            # SQLite backup API captures a consistent live snapshot, including WAL.
            with sqlite3.connect(store.as_uri()+'?mode=ro',uri=True) as source, sqlite3.connect(target/'n8n.sqlite') as dest:
                source.backup(dest)
    (target/'COMPLETE.json').write_text(json.dumps({'database':settings['DB_NAME'],'created_at':datetime.now(timezone.utc).isoformat(),
        'notes':'DPAPI settings require the same Windows user. Restrict access: database backup contains business emails and password hashes.'}),encoding='utf-8')
    return target


def main():
    parser=argparse.ArgumentParser();parser.add_argument('--data',required=True);parser.add_argument('--destination');args=parser.parse_args()
    settings=load_config(args.data)
    target=create_backup(settings,args.destination or settings['BACKUP_DIR'],args.data)
    print('Backup completed:',target)


if __name__=='__main__': main()
