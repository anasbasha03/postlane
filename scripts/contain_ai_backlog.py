"""Stop the demo's pre-incident automatic backlog without deleting any emails."""
from datetime import datetime,timezone
import json
from pathlib import Path
import sys
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from local_config import load_config,save_config
from database import get_db_connection


def main():
    data=Path('.local/customer-runtime')
    if (data/'runtime.json').exists():raise SystemExit('Stop the managed runtime first.')
    # The pause file was saved during initial incident containment. Keep arrivals
    # during this repair eligible, and never move the cutoff on subsequent runs.
    paused_at=datetime.fromtimestamp((data/'settings.dpapi').stat().st_mtime,timezone.utc)
    settings=load_config(data)
    if settings['DB_NAME']!='email_intelligence_demo':raise SystemExit('Restricted to the demo database.')
    cutoff=datetime.fromisoformat(settings.get('AI_AUTOMATIC_SINCE',paused_at.isoformat()))
    settings['AI_AUTOMATIC_SINCE']=cutoff.isoformat()
    settings['AI_PROCESSING_PAUSED']='true'
    save_config(data,settings)
    with get_db_connection() as c:
        accounts=c.execute('SELECT company_id,email_account_id FROM mailbox_sync WHERE enabled').fetchall()
        for account in accounts:
            rows=c.execute("SELECT * FROM processing_jobs WHERE company_id=%s AND email_account_id=%s AND kind='classify' ORDER BY id FOR UPDATE",
                (account['company_id'],account['email_account_id'])).fetchall()
            backup=data/('ai-queue-before-containment-'+datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%S%fZ')+'.json')
            backup.write_text(json.dumps(rows,default=str,indent=2),encoding='utf-8')
            changed=c.execute("""UPDATE processing_jobs j SET status='failed',locked_until=NULL,
                last_error='Historical backlog held. Automatic processing is disabled for this email; individual analysis is available.',updated_at=CURRENT_TIMESTAMP
                WHERE j.company_id=%s AND j.email_account_id=%s AND j.kind='classify' AND j.status IN ('pending','running')
                AND EXISTS(SELECT 1 FROM emails e WHERE e.company_id=j.company_id AND e.email_account_id=j.email_account_id
                    AND e.gmail_message_id=j.provider_message_id AND e.received_at<%s) RETURNING j.id""",
                (account['company_id'],account['email_account_id'],cutoff)).fetchall()
            print('Previously queued/running historical jobs held:',len(changed))
    print('Fixed automatic AI arrival cutoff (UTC):',cutoff.isoformat())
    print('AI remains paused. Emails, interpretations and Gmail history checkpoints preserved.')


if __name__=='__main__':main()
