"""Checksummed, serialized migrations; supports existing installations."""
import hashlib
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parent
LEGACY = {'001_initial_schema.sql': ('companies', None), '002_authentication.sql': ('user_credentials', None),
          '003_dashboard.sql': ('email_replies', None), '004_category_archive.sql': ('category_rules', 'archived_at'),
          '005_outgoing_messages.sql': ('outgoing_messages', None)}


def migrate(connection):
    with connection.transaction():
        connection.execute('SELECT pg_advisory_xact_lock(7210461)')
        connection.execute('CREATE TABLE IF NOT EXISTS schema_migrations(name TEXT PRIMARY KEY, checksum TEXT NOT NULL, applied_at TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP)')
        for path in sorted((ROOT/'database').glob('[0-9]*.sql')):
            text = path.read_text(encoding='utf-8')
            checksum = hashlib.sha256(text.encode()).hexdigest()
            previous = connection.execute('SELECT checksum FROM schema_migrations WHERE name=%s', (path.name,)).fetchone()
            if previous:
                if previous['checksum'] != checksum:
                    raise RuntimeError('Applied migration changed: '+path.name)
                continue
            adopted = False
            if path.name in LEGACY:
                table, column = LEGACY[path.name]
                expected_tables = re.findall(r'CREATE TABLE(?: IF NOT EXISTS)?\s+(\w+)', text, re.IGNORECASE)
                present = [bool(connection.execute('SELECT to_regclass(%s) AS t', ('public.'+name,)).fetchone()['t']) for name in expected_tables]
                if any(present) and not all(present):
                    raise RuntimeError('Partial legacy schema detected; manual inspection required: '+path.name)
                adopted = bool(connection.execute('SELECT to_regclass(%s) AS t', ('public.'+table,)).fetchone()['t'])
                if column and adopted:
                    adopted = bool(connection.execute("SELECT 1 FROM information_schema.columns WHERE table_schema='public' AND table_name=%s AND column_name=%s", (table,column)).fetchone())
            if not adopted:
                connection.execute(text[text.index('BEGIN;')+len('BEGIN;'):text.rindex('COMMIT;')])
            connection.execute('INSERT INTO schema_migrations(name,checksum) VALUES (%s,%s)', (path.name,checksum))
