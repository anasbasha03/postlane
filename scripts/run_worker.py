"""Standalone worker; startup and every cycle resume PostgreSQL checkpoints."""
import logging
import os
from pathlib import Path
import sys
import time
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from dotenv import load_dotenv
if os.getenv('POSTLANE_ENV_FILE'): load_dotenv(os.environ['POSTLANE_ENV_FILE'],override=True)
from database import get_db_connection
from sync_engine import tick
from runtime_logging import configure_logs


def main():
    configure_logs(Path(os.getenv('POSTLANE_DATA_DIR','.local'))/'logs','worker')
    while True:
        try:
            # A session advisory lock elects one worker, even across accidental double launches.
            with get_db_connection() as leader:
                leader.autocommit=True
                if not leader.execute('SELECT pg_try_advisory_lock(7210462) AS acquired').fetchone()['acquired']:
                    return
                with get_db_connection() as c:
                    c.execute('UPDATE mailbox_sync SET next_sync_at=CURRENT_TIMESTAMP WHERE enabled')
                    # We own the singleton worker lock: any previously running AI job
                    # lost its worker. Force uncertainty handling before another paid call.
                    c.execute("UPDATE processing_jobs SET locked_until=CURRENT_TIMESTAMP WHERE kind='classify' AND status='running'")
                while True:
                    leader.execute('SELECT 1')
                    tick()
                    time.sleep(5)
        except Exception:
            logging.getLogger('postlane.worker').error('worker_recovering',exc_info=True)
            time.sleep(15)


if __name__=='__main__': main()
