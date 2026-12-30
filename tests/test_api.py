import unittest
from datetime import datetime, timezone
from uuid import uuid4

import psycopg
from fastapi.testclient import TestClient

from company_context import get_development_company_id
from database import get_db_connection
import main


class RollbackOnlyConnection:
    """Keep endpoint writes in the test transaction for rollback in tearDown."""

    def __init__(self, connection):
        self.connection = connection

    def __enter__(self):
        return self.connection

    def __exit__(self, exc_type, exc_value, traceback):
        return False


class ApiFoundationTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.client = TestClient(main.app)

    def test_health(self):
        response = self.client.get("/health")

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json(), {"status": "ok"})

    def test_current_company(self):
        response = self.client.get("/company")

        self.assertEqual(response.status_code, 200)
        self.assertEqual(set(response.json()), {"id", "name", "created_at"})

    def test_categories_are_tenant_scoped(self):
        response = self.client.get("/categories")

        self.assertEqual(response.status_code, 200)
        categories = response.json()
        self.assertEqual([category["id"] for category in categories], sorted(category["id"] for category in categories))
        for category in categories:
            self.assertEqual(set(category), {"id", "name", "created_at"})

    def test_other_company_context_cannot_read_categories(self):
        categories_response = self.client.get("/categories")
        self.assertEqual(categories_response.status_code, 200)
        category_id = categories_response.json()[0]["id"]

        main.app.dependency_overrides[get_development_company_id] = lambda: 999999999
        try:
            categories_response = self.client.get("/categories")
            category_emails_response = self.client.get(
                f"/categories/{category_id}/emails"
            )
        finally:
            main.app.dependency_overrides.pop(get_development_company_id, None)

        self.assertEqual(categories_response.status_code, 200)
        self.assertEqual(categories_response.json(), [])
        self.assertEqual(category_emails_response.status_code, 404)
        self.assertEqual(
            category_emails_response.json(), {"detail": "Category was not found."}
        )

    def test_category_emails_are_tenant_scoped(self):
        categories_response = self.client.get("/categories")
        self.assertEqual(categories_response.status_code, 200)
        category_id = categories_response.json()[0]["id"]

        response = self.client.get(f"/categories/{category_id}/emails")

        self.assertEqual(response.status_code, 200)
        for email in response.json():
            self.assertEqual(
                set(email),
                {"id", "sender", "subject", "category", "received_at"},
            )

    def test_nonexistent_category_returns_not_found(self):
        response = self.client.get("/categories/999999999/emails")

        self.assertEqual(response.status_code, 404)
        self.assertEqual(response.json(), {"detail": "Category was not found."})

    def test_emails_are_tenant_scoped(self):
        response = self.client.get("/emails")

        self.assertEqual(response.status_code, 200)
        emails = response.json()
        self.assertEqual(
            set(emails[0]),
            {"id", "sender", "subject", "category", "received_at"},
        )

    def test_existing_email_detail(self):
        emails_response = self.client.get("/emails")
        self.assertEqual(emails_response.status_code, 200)
        emails = emails_response.json()
        self.assertTrue(emails)

        response = self.client.get(f"/emails/{emails[0]['id']}")

        self.assertEqual(response.status_code, 200)
        self.assertEqual(
            set(response.json()),
            {
                "id",
                "sender",
                "subject",
                "body",
                "category",
                "received_at",
                "thread_id",
                "email_account_id",
                "gmail_message_id",
            },
        )

    def test_nonexistent_email_returns_not_found(self):
        response = self.client.get("/emails/999999999")

        self.assertEqual(response.status_code, 404)
        self.assertEqual(response.json(), {"detail": "Email was not found."})

    def test_invalid_email_id_returns_validation_error(self):
        response = self.client.get("/emails/not-an-integer")

        self.assertEqual(response.status_code, 422)

    def test_unresolved_tenant_cannot_read_emails(self):
        main.app.dependency_overrides[get_development_company_id] = lambda: 999999999
        try:
            response = self.client.get("/emails")
        finally:
            main.app.dependency_overrides.pop(get_development_company_id, None)

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json(), [])

    def test_interpretation_database_failure_is_safe(self):
        original_connection_factory = main.get_db_connection

        def unavailable_connection():
            raise psycopg.OperationalError("test database failure")

        main.get_db_connection = unavailable_connection
        try:
            response = self.client.get("/emails/1/interpretation")
        finally:
            main.get_db_connection = original_connection_factory

        self.assertEqual(response.status_code, 503)
        self.assertEqual(
            response.json(), {"detail": "Database is temporarily unavailable."}
        )


class EmailIngestionTests(unittest.TestCase):
    def setUp(self):
        self.company_id = get_development_company_id()
        self.connection = get_db_connection()
        self.original_connection_factory = main.get_db_connection
        main.get_db_connection = lambda: RollbackOnlyConnection(self.connection)
        self.client = TestClient(main.app)

        with self.connection.cursor() as cursor:
            cursor.execute(
                """
                SELECT id
                FROM email_accounts
                WHERE company_id = %s
                ORDER BY id
                LIMIT 1;
                """,
                (self.company_id,),
            )
            account = cursor.fetchone()

        if account is None:
            self.skipTest("The development company has no email account.")
        self.email_account_id = account["id"]

    def tearDown(self):
        main.get_db_connection = self.original_connection_factory
        main.app.dependency_overrides.pop(get_development_company_id, None)
        self.connection.rollback()
        self.connection.close()

    def payload(self, *, gmail_thread_id: str | None = None) -> dict:
        unique_id = uuid4().hex
        return {
            "email_account_id": self.email_account_id,
            "gmail_message_id": f"test-message-{unique_id}",
            "gmail_thread_id": gmail_thread_id or f"test-thread-{unique_id}",
            "sender": "sender@example.test",
            "subject": "Ingestion test email",
            "body": "Original test email body.",
            "received_at": datetime.now(timezone.utc).isoformat(),
        }

    def test_new_email_is_persisted_with_a_new_thread(self):
        payload = self.payload()

        response = self.client.post("/emails/ingest", json=payload)

        self.assertEqual(response.status_code, 200)
        result = response.json()
        self.assertEqual(result["status"], "created")

        with self.connection.cursor() as cursor:
            cursor.execute(
                """
                SELECT emails.gmail_message_id, threads.gmail_thread_id
                FROM emails
                JOIN threads ON threads.id = emails.thread_id
                WHERE emails.id = %s;
                """,
                (result["email_id"],),
            )
            stored_email = cursor.fetchone()

        self.assertEqual(stored_email["gmail_message_id"], payload["gmail_message_id"])
        self.assertEqual(stored_email["gmail_thread_id"], payload["gmail_thread_id"])

    def test_duplicate_message_is_idempotent(self):
        payload = self.payload()

        first_response = self.client.post("/emails/ingest", json=payload)
        second_response = self.client.post("/emails/ingest", json=payload)

        self.assertEqual(first_response.status_code, 200)
        self.assertEqual(second_response.status_code, 200)
        self.assertEqual(first_response.json()["status"], "created")
        self.assertEqual(second_response.json()["status"], "already_exists")
        self.assertEqual(first_response.json()["email_id"], second_response.json()["email_id"])

        with self.connection.cursor() as cursor:
            cursor.execute(
                "SELECT count(*) AS count FROM emails WHERE gmail_message_id = %s;",
                (payload["gmail_message_id"],),
            )
            self.assertEqual(cursor.fetchone()["count"], 1)

    def test_existing_thread_is_reused(self):
        shared_thread_id = f"test-thread-{uuid4().hex}"
        first_response = self.client.post(
            "/emails/ingest", json=self.payload(gmail_thread_id=shared_thread_id)
        )
        second_response = self.client.post(
            "/emails/ingest", json=self.payload(gmail_thread_id=shared_thread_id)
        )

        self.assertEqual(first_response.status_code, 200)
        self.assertEqual(second_response.status_code, 200)
        self.assertEqual(first_response.json()["thread_id"], second_response.json()["thread_id"])

        with self.connection.cursor() as cursor:
            cursor.execute(
                """
                SELECT count(*) AS count
                FROM threads
                WHERE company_id = %s
                    AND gmail_thread_id = %s;
                """,
                (self.company_id, shared_thread_id),
            )
            self.assertEqual(cursor.fetchone()["count"], 1)

    def test_invalid_email_account_is_not_disclosed(self):
        payload = self.payload()
        payload["email_account_id"] = self.email_account_id + 999999

        response = self.client.post("/emails/ingest", json=payload)

        self.assertEqual(response.status_code, 404)
        self.assertEqual(response.json(), {"detail": "Email account was not found."})

    def test_other_company_context_cannot_use_this_email_account(self):
        main.app.dependency_overrides[get_development_company_id] = (
            lambda: self.company_id + 999999
        )
        try:
            response = self.client.post("/emails/ingest", json=self.payload())
        finally:
            main.app.dependency_overrides.pop(get_development_company_id, None)

        self.assertEqual(response.status_code, 404)
        self.assertEqual(response.json(), {"detail": "Email account was not found."})

    def test_invalid_payload_is_rejected(self):
        payload = self.payload()
        payload["company_id"] = self.company_id

        response = self.client.post("/emails/ingest", json=payload)

        self.assertEqual(response.status_code, 422)


class InterpretationPersistenceTests(unittest.TestCase):
    def setUp(self):
        self.company_id = get_development_company_id()
        self.connection = get_db_connection()
        self.original_connection_factory = main.get_db_connection
        main.get_db_connection = lambda: RollbackOnlyConnection(self.connection)
        self.client = TestClient(main.app)

        with self.connection.cursor() as cursor:
            cursor.execute(
                """
                SELECT id
                FROM emails
                WHERE company_id = %s
                ORDER BY id
                LIMIT 1;
                """,
                (self.company_id,),
            )
            email = cursor.fetchone()
            cursor.execute(
                """
                SELECT id
                FROM categories
                WHERE company_id = %s
                ORDER BY id
                LIMIT 1;
                """,
                (self.company_id,),
            )
            category = cursor.fetchone()

        if email is None or category is None:
            self.skipTest("The development company needs an email and category.")

        self.email_id = email["id"]
        self.category_id = category["id"]

    def tearDown(self):
        main.get_db_connection = self.original_connection_factory
        main.app.dependency_overrides.pop(get_development_company_id, None)
        self.connection.rollback()
        self.connection.close()

    def payload(self, **overrides) -> dict:
        payload = {
            "category_id": self.category_id,
            "extracted_data": {"source": "test"},
            "classification_status": "classified",
        }
        payload.update(overrides)
        return payload

    def test_interpretation_is_created(self):
        response = self.client.post(
            f"/emails/{self.email_id}/interpretation", json=self.payload()
        )

        self.assertEqual(response.status_code, 200)
        result = response.json()
        self.assertEqual(result["email_id"], self.email_id)
        self.assertEqual(result["category_id"], self.category_id)
        self.assertEqual(result["extracted_data"], {"source": "test"})
        self.assertEqual(result["classification_status"], "classified")

        with self.connection.cursor() as cursor:
            cursor.execute(
                """
                SELECT count(*) AS count
                FROM ai_interpretations
                WHERE company_id = %s
                    AND email_id = %s;
                """,
                (self.company_id, self.email_id),
            )
            self.assertEqual(cursor.fetchone()["count"], 1)

    def test_interpretation_is_updated_without_creating_a_duplicate(self):
        first_response = self.client.post(
            f"/emails/{self.email_id}/interpretation", json=self.payload()
        )
        second_response = self.client.post(
            f"/emails/{self.email_id}/interpretation",
            json=self.payload(
                extracted_data={"source": "updated-test"},
                classification_status="needs_review",
            ),
        )

        self.assertEqual(first_response.status_code, 200)
        self.assertEqual(second_response.status_code, 200)
        self.assertEqual(
            first_response.json()["interpretation_id"],
            second_response.json()["interpretation_id"],
        )
        self.assertEqual(second_response.json()["extracted_data"], {"source": "updated-test"})
        self.assertEqual(second_response.json()["classification_status"], "needs_review")

        with self.connection.cursor() as cursor:
            cursor.execute(
                """
                SELECT count(*) AS count
                FROM ai_interpretations
                WHERE company_id = %s
                    AND email_id = %s;
                """,
                (self.company_id, self.email_id),
            )
            self.assertEqual(cursor.fetchone()["count"], 1)

    def test_stored_interpretation_can_be_retrieved(self):
        create_response = self.client.post(
            f"/emails/{self.email_id}/interpretation", json=self.payload()
        )
        response = self.client.get(f"/emails/{self.email_id}/interpretation")

        self.assertEqual(create_response.status_code, 200)
        self.assertEqual(response.status_code, 200)
        result = response.json()
        self.assertEqual(
            result["interpretation_id"], create_response.json()["interpretation_id"]
        )
        self.assertEqual(result["email_id"], self.email_id)
        self.assertEqual(result["category_id"], self.category_id)
        self.assertIsInstance(result["category"], str)
        self.assertEqual(result["extracted_data"], {"source": "test"})
        self.assertEqual(result["classification_status"], "classified")

    def test_interpretation_for_nonexistent_email_returns_not_found(self):
        response = self.client.get("/emails/999999999/interpretation")

        self.assertEqual(response.status_code, 404)
        self.assertEqual(response.json(), {"detail": "Email was not found."})

    def test_email_without_interpretation_returns_not_found(self):
        response = self.client.get(f"/emails/{self.email_id}/interpretation")

        self.assertEqual(response.status_code, 404)
        self.assertEqual(
            response.json(), {"detail": "Interpretation was not found."}
        )

    def test_other_company_cannot_read_interpretation(self):
        self.client.post(
            f"/emails/{self.email_id}/interpretation", json=self.payload()
        )
        main.app.dependency_overrides[get_development_company_id] = lambda: 999999999
        try:
            response = self.client.get(f"/emails/{self.email_id}/interpretation")
        finally:
            main.app.dependency_overrides.pop(get_development_company_id, None)

        self.assertEqual(response.status_code, 404)
        self.assertEqual(response.json(), {"detail": "Email was not found."})

    def test_invalid_category_returns_not_found(self):
        response = self.client.post(
            f"/emails/{self.email_id}/interpretation",
            json=self.payload(category_id=999999999),
        )

        self.assertEqual(response.status_code, 404)
        self.assertEqual(response.json(), {"detail": "Category was not found."})

    def test_other_company_cannot_access_email(self):
        main.app.dependency_overrides[get_development_company_id] = lambda: 999999999
        try:
            response = self.client.post(
                f"/emails/{self.email_id}/interpretation", json=self.payload()
            )
        finally:
            main.app.dependency_overrides.pop(get_development_company_id, None)

        self.assertEqual(response.status_code, 404)
        self.assertEqual(response.json(), {"detail": "Email was not found."})

    def test_other_company_category_cannot_be_used(self):
        with self.connection.cursor() as cursor:
            cursor.execute(
                "INSERT INTO companies (name) VALUES (%s) RETURNING id;",
                (f"Test company {uuid4().hex}",),
            )
            other_company_id = cursor.fetchone()["id"]
            cursor.execute(
                """
                INSERT INTO categories (company_id, name)
                VALUES (%s, %s)
                RETURNING id;
                """,
                (other_company_id, f"Test category {uuid4().hex}"),
            )
            other_category_id = cursor.fetchone()["id"]

        response = self.client.post(
            f"/emails/{self.email_id}/interpretation",
            json=self.payload(category_id=other_category_id),
        )

        self.assertEqual(response.status_code, 404)
        self.assertEqual(response.json(), {"detail": "Category was not found."})

    def test_invalid_classification_status_is_rejected(self):
        response = self.client.post(
            f"/emails/{self.email_id}/interpretation",
            json=self.payload(classification_status="unknown"),
        )

        self.assertEqual(response.status_code, 422)
