"""Explicit, backed-up reset of this installation's demo inbox only."""
import argparse
from datetime import datetime, timezone
import json
from pathlib import Path
import sys

sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from database import get_db_connection
from deployment.backup import create_backup
from local_config import load_config


def clear_company_messages(connection,company,since):
    """Keep mailbox/category settings, paid-attempt history and outgoing send records."""
    counts=connection.execute('SELECT count(*) AS emails FROM emails WHERE company_id=%s',(company,)).fetchone()
    connection.execute('DELETE FROM email_replies WHERE company_id=%s',(company,))
    connection.execute('DELETE FROM emails WHERE company_id=%s',(company,))
    connection.execute('DELETE FROM threads WHERE company_id=%s',(company,))
    connection.execute('''UPDATE processing_jobs SET status='done',locked_until=NULL,generation=generation+1,
        last_error='Demo inbox cleared by owner; historical jobs held.',updated_at=CURRENT_TIMESTAMP WHERE company_id=%s''',(company,))
    connection.execute('''UPDATE mailbox_sync SET initial_since=%s,history_id=NULL,full_history_id=NULL,page_token=NULL,
        failures=0,last_error=NULL,next_sync_at=CURRENT_TIMESTAMP WHERE company_id=%s''',(since,company))
    return counts['emails']


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--data',required=True);parser.add_argument('--clear',action='store_true',required=True)
    args=parser.parse_args();data=Path(args.data).resolve();settings=load_config(data)
    if settings['DB_NAME']!='email_intelligence_demo':raise SystemExit('Only the demo database can be cleared by this tool.')
    if (data/'runtime.json').exists():raise SystemExit('Stop the demo before clearing its inbox.')
    with get_db_connection() as connection:
        membership=connection.execute('''SELECT a.company_id FROM email_accounts a JOIN mailbox_sync s
            ON s.email_account_id=a.id AND s.company_id=a.company_id WHERE a.id=%s''',
            (int(settings['CONNECTED_GMAIL_ACCOUNT_ID']),)).fetchone()
        if not membership:raise SystemExit('A verified demo company context is required.')
        company=membership['company_id']
        if settings.get('LOCAL_COMPANY_ID') and company!=int(settings['LOCAL_COMPANY_ID']):
            raise SystemExit('Installation company context does not match; stopped.')
    backup=create_backup(settings,settings['BACKUP_DIR'],data)
    since=datetime.now(timezone.utc)
    with get_db_connection() as connection:
        if connection.info.dbname!='email_intelligence_demo':raise SystemExit('Unexpected database; stopped.')
        before=connection.execute('SELECT company_id,count(*) AS count FROM emails WHERE company_id<>%s GROUP BY company_id ORDER BY company_id',(company,)).fetchall()
        removed=clear_company_messages(connection,company,since)
        after=connection.execute('SELECT company_id,count(*) AS count FROM emails WHERE company_id<>%s GROUP BY company_id ORDER BY company_id',(company,)).fetchall()
        if before!=after:raise RuntimeError('Other-company counts changed; transaction will roll back.')
    print(json.dumps({'database':'email_intelligence_demo','company_id':company,'messages_removed':removed,
        'backup':str(backup),'new_mail_start':since.isoformat(),'gmail_deleted':False,'other_companies_unchanged':True}))


if __name__=='__main__':main()
