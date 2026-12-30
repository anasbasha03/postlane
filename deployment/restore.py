"""Restore into a NEW PostgreSQL database; existing databases are never overwritten."""
import argparse
from getpass import getpass
import os
from pathlib import Path
import subprocess
import sys
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
import psycopg
from psycopg import sql
from local_config import load_config,save_config


def restore_database(settings, backup, target, admin_password):
    backup=Path(backup)
    if not (backup/'COMPLETE.json').is_file(): raise ValueError('Choose a complete backup directory.')
    if not target.startswith('postlane_restore_') or not target.replace('_','').isalnum() or len(target)>60:
        raise ValueError('New database name must begin postlane_restore_ and contain only letters, numbers or underscores.')
    if target==settings['DB_NAME']: raise ValueError('Refusing to overwrite the active database.')
    with psycopg.connect(host=settings['DB_HOST'],port=settings['DB_PORT'],dbname='postgres',user='postgres',password=admin_password,autocommit=True) as c:
        if c.execute('SELECT 1 FROM pg_database WHERE datname=%s',(target,)).fetchone(): raise ValueError('Restore database already exists. No changes made.')
        c.execute(sql.SQL('CREATE DATABASE {} OWNER {} TEMPLATE template0').format(sql.Identifier(target),sql.Identifier(settings['DB_USER'])))
    command=[str(Path(settings['PG_BIN'])/'pg_restore.exe'),'--exit-on-error','--single-transaction','--no-owner','--no-acl',
        '-h',settings['DB_HOST'],'-p',str(settings['DB_PORT']),'-U',settings['DB_USER'],'-d',target,str(backup/'database.dump')]
    result=subprocess.run(command,env=dict(os.environ,PGPASSWORD=settings['DB_PASSWORD']),capture_output=True,timeout=600)
    if result.returncode: raise RuntimeError('Restore failed; original database is untouched. The new database was retained for inspection.')


def main():
    parser=argparse.ArgumentParser();parser.add_argument('--data',required=True);parser.add_argument('--backup',required=True)
    parser.add_argument('--database',required=True);parser.add_argument('--activate',action='store_true');args=parser.parse_args()
    data=Path(args.data);settings=load_config(data)
    if (data/'runtime.json').exists(): raise SystemExit('Stop Postlane before restoring.')
    print('This restores a new database. The current database remains intact. Activation changes which database this app opens.')
    if input('Type RESTORE '+args.database+' to continue: ')!='RESTORE '+args.database: raise SystemExit('Cancelled.')
    restore_database(settings,args.backup,args.database,getpass('Local PostgreSQL postgres password: '))
    if args.activate:
        settings['DB_NAME']=args.database
        save_config(data,settings)
    print('Restore complete. Original database retained. Reconnect OAuth credentials if restoring on a different Windows installation.')


if __name__=='__main__': main()
