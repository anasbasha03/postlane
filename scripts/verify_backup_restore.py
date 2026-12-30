"""Development recovery drill: retain backup, restore and remove only a new test DB."""
import argparse
from pathlib import Path
import sys
from uuid import uuid4
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import psycopg
from psycopg import sql
from local_config import load_config
from deployment.backup import create_backup
from deployment.restore import restore_database


def counts(connection):
    tables = ('companies', 'users', 'email_accounts', 'categories', 'threads', 'emails',
              'attachments', 'ai_interpretations', 'email_replies', 'outgoing_messages')
    return {table: connection.execute(sql.SQL('SELECT count(*) FROM {}').format(sql.Identifier(table))).fetchone()[0] for table in tables}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--data', required=True)
    args = parser.parse_args()
    settings = load_config(args.data)
    if settings['DB_NAME'] != 'email_intelligence_demo' or settings['DB_USER'] != 'postgres':
        raise SystemExit('This development drill is restricted to the established demo connection.')
    parameters = dict(host=settings['DB_HOST'], port=settings['DB_PORT'], user=settings['DB_USER'], password=settings['DB_PASSWORD'])
    backup = create_backup(settings, Path(args.data).parent / 'backups', args.data)
    target = 'postlane_restore_smoke_' + uuid4().hex
    created = False
    try:
        restore_database(settings, backup, target, settings['DB_PASSWORD'])
        created = True
        with psycopg.connect(**parameters, dbname=target) as restored, psycopg.connect(**parameters, dbname=settings['DB_NAME']) as source:
            restored_counts, source_counts = counts(restored), counts(source)
            if restored_counts != source_counts:
                raise RuntimeError('Counts changed during backup or do not match; inspect the retained backup.')
            assert restored.execute('SELECT count(*) FROM schema_migrations').fetchone()[0] == 6
            print('Backup/restore matched all 10 business-table counts:', restored_counts)
        print('Recovery backup retained:', backup)
    finally:
        if created:
            assert target.startswith('postlane_restore_smoke_') and target != settings['DB_NAME']
            with psycopg.connect(**parameters, dbname='postgres', autocommit=True) as admin:
                admin.execute(sql.SQL('DROP DATABASE {} WITH (FORCE)').format(sql.Identifier(target)))
            print('Only the newly created recovery-test database was removed. Source database unchanged.')


if __name__ == '__main__':
    main()
