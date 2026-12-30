"""Backed-up personal-inbox conversion for an explicitly selected local mailbox."""
import argparse
from datetime import datetime,timezone
import json
from pathlib import Path
import sys

sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from database import get_db_connection
from deployment.backup import create_backup
from installation import configured_account
from local_config import load_config,save_config
from personal_categories import PERSONAL_CATEGORIES,apply_personal_categories
from scripts.clear_demo_messages import clear_company_messages


def resolve_mailbox(connection, settings, address):
    account=connection.execute('''SELECT a.id,a.company_id,a.email_address,c.name FROM email_accounts a
        JOIN companies c ON c.id=a.company_id WHERE lower(a.email_address)=lower(%s) AND a.id=%s''',
        (address,int(settings['CONNECTED_GMAIL_ACCOUNT_ID']))).fetchone()
    if not account or str(account['id'])!=configured_account(connection,account['company_id']):
        raise ValueError('The selected mailbox is not this installation\'s configured account.')
    if settings.get('LOCAL_COMPANY_ID') and str(account['company_id'])!=str(settings['LOCAL_COMPANY_ID']):
        raise ValueError('The selected mailbox belongs to a different workspace.')
    return account


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--data',required=True);parser.add_argument('--mailbox',required=True)
    parser.add_argument('--workspace-name',default='Postlane Personal')
    parser.add_argument('--apply',action='store_true');parser.add_argument('--fresh-inbox',action='store_true')
    args=parser.parse_args();data=Path(args.data).resolve();settings=load_config(data)
    if args.apply and (data/'runtime.json').exists():raise ValueError('Stop Postlane before applying personal settings.')
    with get_db_connection() as connection:
        connection.execute('SET TRANSACTION READ ONLY')
        account=resolve_mailbox(connection,settings,args.mailbox)
        count=connection.execute('SELECT count(*) AS n FROM emails WHERE company_id=%s',(account['company_id'],)).fetchone()['n']
    if not args.apply:
        print(json.dumps({'mailbox':account['email_address'],'workspace_id':account['company_id'],'stored_emails':count,
            'categories':[category[0] for category in PERSONAL_CATEGORIES],'fresh_inbox_requested':args.fresh_inbox,'applied':False}))
        return
    backup=create_backup(settings,settings['BACKUP_DIR'],data)
    since=datetime.now(timezone.utc)
    with get_db_connection() as connection:
        account=resolve_mailbox(connection,settings,args.mailbox);company=account['company_id']
        other_before=connection.execute('SELECT company_id,count(*) AS n FROM emails WHERE company_id<>%s GROUP BY company_id ORDER BY company_id',(company,)).fetchall()
        categories=apply_personal_categories(connection,company,archive_existing=True,workspace_name=args.workspace_name)
        removed=clear_company_messages(connection,company,since) if args.fresh_inbox else 0
        other_after=connection.execute('SELECT company_id,count(*) AS n FROM emails WHERE company_id<>%s GROUP BY company_id ORDER BY company_id',(company,)).fetchall()
        if other_before!=other_after:raise ValueError('Other-workspace email counts changed; rolling back.')
    # Keep credentials intact; make the existing installation local and personal.
    settings.update(DEMO_MODE='false',LOCAL_COMPANY_ID=str(company),APP_HOST='127.0.0.1')
    if args.fresh_inbox:
        settings['AI_AUTOMATIC_SINCE']=since.isoformat()
    # Remain paused until workflow deployment and Gmail authorization are ready.
    settings['AI_PROCESSING_PAUSED']='true'
    settings.pop('AI_PAUSE_REASON',None)
    save_config(data,settings)
    print(json.dumps({'mailbox':account['email_address'],'workspace_id':company,'categories':categories,'emails_removed_locally':removed,
        'gmail_deleted':False,'other_workspaces_unchanged':True,'backup':str(backup),'new_mail_start':since.isoformat() if args.fresh_inbox else None,
        'ai_processing_paused':True}))


if __name__=='__main__':
    try:main()
    except Exception as error:raise SystemExit('Personal setup stopped safely: '+type(error).__name__+'. No credentials printed.') from None
