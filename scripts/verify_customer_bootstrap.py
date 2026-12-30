"""Exercise first-run bootstrap with a disposable database and least-privilege role."""
from pathlib import Path
import secrets
import sys
from unittest.mock import patch
from uuid import uuid4
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
import psycopg
from psycopg import sql
from local_config import load_config
from installation import validate_runtime
from deployment import bootstrap


def main():
    root=Path(__file__).resolve().parents[1]
    existing=load_config(root/'.local/customer-runtime')
    if existing['DB_USER']!='postgres' or existing['DB_NAME']!='email_intelligence_demo':
        raise SystemExit('Restricted to this development demo connection.')
    parameters=dict(host=existing['DB_HOST'],port=existing['DB_PORT'],user='postgres',password=existing['DB_PASSWORD'])
    name='postlane_install_test_'+uuid4().hex[:12]
    role=name+'_app';data=root/'.local'/name
    password=secrets.token_urlsafe(30)
    try:
        answers=['Disposable install test','install-test-admin',name,str(existing['DB_PORT'])]
        with patch('sys.argv',['bootstrap','--data',str(data),'--pg-bin',existing['PG_BIN'],'--port','8011','--n8n-port','5679']),\
             patch('builtins.input',side_effect=answers),patch('deployment.bootstrap.getpass',side_effect=[password,password,existing['DB_PASSWORD']]):
            bootstrap.main()
        settings=load_config(data);validate_runtime()
        with psycopg.connect(host=settings['DB_HOST'],port=settings['DB_PORT'],user=settings['DB_USER'],password=settings['DB_PASSWORD'],dbname=name) as c:
            assert c.execute('SELECT count(*) FROM schema_migrations').fetchone()[0]==6
            assert c.execute('SELECT count(*) FROM companies').fetchone()[0]==1
            assert c.execute('SELECT count(*) FROM emails').fetchone()[0]==0
            assert c.execute("SELECT count(*) FROM categories WHERE system_role='spam'").fetchone()[0]==1
            hashed=c.execute('SELECT password_hash FROM user_credentials').fetchone()[0]
            assert bootstrap.hasher.verify(hashed,password)
            assert c.execute('SELECT rolsuper,rolcreatedb,rolcreaterole FROM pg_roles WHERE rolname=current_user').fetchone()==(False,False,False)
        print('Fresh bootstrap passed: six migrations, one company, chosen admin password, no emails, provider Spam and nonsuperuser role.')
    finally:
        assert name.startswith('postlane_install_test_') and name!=existing['DB_NAME']
        with psycopg.connect(**parameters,dbname='postgres',autocommit=True) as c:
            if c.execute('SELECT 1 FROM pg_database WHERE datname=%s',(name,)).fetchone():
                c.execute(sql.SQL('DROP DATABASE {} WITH (FORCE)').format(sql.Identifier(name)))
            if c.execute('SELECT 1 FROM pg_roles WHERE rolname=%s',(role,)).fetchone():
                c.execute(sql.SQL('DROP ROLE {}').format(sql.Identifier(role)))
        print('Only the disposable installation database and role were removed. Development databases unchanged.')


if __name__=='__main__':main()
