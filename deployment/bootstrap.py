"""Technician-run first installation. Passwords are entered privately, never printed."""
import argparse
from datetime import datetime,timezone
from getpass import getpass
import os
from pathlib import Path
import secrets
import sys
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
import psycopg
from psycopg import sql
from psycopg.rows import dict_row
from local_config import save_config
from migrations import migrate
from authentication import hasher
from personal_categories import apply_personal_categories


def main():
    parser=argparse.ArgumentParser();parser.add_argument('--data',required=True);parser.add_argument('--pg-bin',required=True)
    parser.add_argument('--port',type=int,default=8010);parser.add_argument('--n8n-port',type=int,default=5678)
    args=parser.parse_args(); data=Path(args.data)
    if (data/'settings.dpapi').exists(): raise SystemExit('Installation configuration already exists. Use upgrade, not setup.')
    company=input('Workspace name: ').strip();login=input('Administrator login name: ').strip().lower()
    password=getpass('Choose administrator password (15+ characters): ')
    if not company or not login or len(password)<15 or password!=getpass('Confirm administrator password: '): raise SystemExit('Invalid company, login or password confirmation.')
    database=input('New local database name [postlane_customer]: ').strip() or 'postlane_customer'
    if not database.replace('_','').isalnum() or len(database)>40: raise SystemExit('Use letters, digits and underscores for the database name.')
    dbport=input('Local PostgreSQL port [5432]: ').strip() or '5432'
    admin=getpass('Local PostgreSQL postgres password (used once for setup): ')
    dbpassword=secrets.token_urlsafe(40); role=database+'_app'
    with psycopg.connect(host='127.0.0.1',port=dbport,dbname='postgres',user='postgres',password=admin,autocommit=True) as c:
        if c.execute('SELECT 1 FROM pg_database WHERE datname=%s',(database,)).fetchone() or c.execute('SELECT 1 FROM pg_roles WHERE rolname=%s',(role,)).fetchone():
            raise SystemExit('Database or application role already exists. No changes made.')
        c.execute(sql.SQL('CREATE ROLE {} LOGIN PASSWORD {} NOSUPERUSER NOCREATEDB NOCREATEROLE').format(sql.Identifier(role),sql.Literal(dbpassword)))
        c.execute(sql.SQL('CREATE DATABASE {} OWNER {}').format(sql.Identifier(database),sql.Identifier(role)))
    admin=None
    with psycopg.connect(host='127.0.0.1',port=dbport,dbname=database,user=role,password=dbpassword,row_factory=dict_row) as c:
        migrate(c)
        cid=c.execute('INSERT INTO companies(name) VALUES (%s) RETURNING id',(company,)).fetchone()['id']
        uid=c.execute("INSERT INTO users(company_id,name,email,role) VALUES (%s,'Administrator','admin@local.invalid','owner') RETURNING id",(cid,)).fetchone()['id']
        c.execute('INSERT INTO user_credentials(user_id,login_name,password_hash) VALUES (%s,%s,%s)',(uid,login,hasher.hash(password)))
        apply_personal_categories(c,cid)
    base=f'http://127.0.0.1:{args.n8n_port}'
    settings=dict(DB_HOST='127.0.0.1',DB_PORT=dbport,DB_NAME=database,DB_USER=role,DB_PASSWORD=dbpassword,
        AUTH_MODE='authenticated',APP_ENV='local',LOCAL_COMPANY_ID=str(cid),APP_HOST='127.0.0.1',APP_PORT=str(args.port),APP_ORIGIN=f'http://127.0.0.1:{args.port}',
        DEMO_MODE='false',REPLY_MODE='n8n',N8N_PORT=str(args.n8n_port),N8N_EDITOR_URL=f'http://localhost:{args.n8n_port}',N8N_HEALTH_URL=base+'/healthz/readiness',
        N8N_GMAIL_URL=base+'/webhook/postlane-gmail',N8N_CLASSIFY_URL=base+'/webhook/postlane-classify',N8N_REPLY_URL=base+'/webhook/postlane-reply',N8N_SEND_URL=base+'/webhook/postlane-send',
        N8N_WEBHOOK_SECRET=secrets.token_urlsafe(40),N8N_ENCRYPTION_KEY=secrets.token_urlsafe(40),PG_BIN=args.pg_bin,
        BACKUP_DIR=str(data/'backups'),AI_AUTOMATIC_SINCE=datetime.now(timezone.utc).isoformat())
    save_config(data,settings)
    print('Customer database and administrator created. Secrets protected with Windows DPAPI. No default password or sample emails installed.')


if __name__=='__main__':
    try: main()
    except Exception: raise SystemExit('Setup failed. No credentials printed. Check prerequisites and PostgreSQL access before retrying.') from None
