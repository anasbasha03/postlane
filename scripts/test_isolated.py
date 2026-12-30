"""Run all tests in a disposable PostgreSQL database, never the development DB."""

import os
from pathlib import Path
import subprocess
import sys
from uuid import uuid4

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

import psycopg
from psycopg import sql
from database import get_db_connection


def main():
    test_name = "aei_test_" + uuid4().hex
    with get_db_connection() as source:
        parameters = source.info.get_parameters()
    parameters["password"] = os.getenv("DB_PASSWORD")
    parameters["dbname"] = "postgres"
    with psycopg.connect(**parameters, autocommit=True) as admin:
        admin.execute(sql.SQL("CREATE DATABASE {} TEMPLATE template0").format(sql.Identifier(test_name)))
        try:
            parameters["dbname"] = test_name
            with psycopg.connect(**parameters, autocommit=True) as connection:
                schema = (ROOT / "database/001_initial_schema.sql").read_text()
                connection.execute(schema[schema.index("BEGIN;"):])
                connection.execute((ROOT / "database/002_authentication.sql").read_text())
                connection.execute((ROOT / "database/003_dashboard.sql").read_text())
                connection.execute((ROOT / "database/004_category_archive.sql").read_text())
                connection.execute((ROOT / "database/005_outgoing_messages.sql").read_text())
                connection.execute((ROOT / "database/006_local_product.sql").read_text())
                for suffix in ("A", "B"):
                    company = connection.execute("INSERT INTO companies(name) VALUES (%s) RETURNING id", ("Fixture " + suffix,)).fetchone()[0]
                    connection.execute("INSERT INTO users(company_id,name,email,role) VALUES (%s,%s,%s,'owner')", (company, "Test " + suffix, suffix + "@example.test"))
                    account = connection.execute("INSERT INTO email_accounts(company_id,email_address,provider) VALUES (%s,%s,'gmail') RETURNING id", (company, suffix + "@example.test")).fetchone()[0]
                    category = connection.execute("INSERT INTO categories(company_id,name) VALUES (%s,'Reservations') RETURNING id", (company,)).fetchone()[0]
                    thread = connection.execute("INSERT INTO threads(company_id,gmail_thread_id) VALUES (%s,%s) RETURNING id", (company, "thread-" + suffix)).fetchone()[0]
                    connection.execute("""INSERT INTO emails(company_id,email_account_id,thread_id,category_id,gmail_message_id,sender,subject,body,received_at)
                        VALUES (%s,%s,%s,%s,%s,'sender@example.test','Synthetic reservation','Synthetic body',CURRENT_TIMESTAMP)""",
                        (company, account, thread, category, "message-" + suffix))
            environment = dict(os.environ, DB_NAME=test_name, APP_ENV="development", AUTH_MODE="development",
                               DEV_COMPANY_ID="1", AEI_ISOLATED_TEST_DB=test_name, AI_PROCESSING_PAUSED="false")
            # Tests must never load or edit an installation's live protected settings.
            environment.pop("POSTLANE_DATA_DIR", None)
            result = subprocess.run([sys.executable, "-m", "unittest", "discover", "-s", "tests", "-v"], cwd=ROOT, env=environment)
            return result.returncode
        finally:
            # Exact randomly generated name; never a caller-supplied database.
            admin.execute(sql.SQL("DROP DATABASE {} WITH (FORCE)").format(sql.Identifier(test_name)))
            print("Disposable test database removed; development tables were not used by tests.")


if __name__ == "__main__":
    raise SystemExit(main())
