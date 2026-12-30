"""Access-boundary tests: no PostgreSQL connection or persistent fixtures."""

import os
import unittest
from unittest.mock import patch

from fastapi import HTTPException
from fastapi.testclient import TestClient

import main
from company_context import get_development_company_id


class CompanyContextTests(unittest.TestCase):
    def setUp(self):
        mode = patch.dict(os.environ, {"AUTH_MODE": "development"})
        mode.start()
        self.addCleanup(mode.stop)

    def test_local_context_requires_explicit_development_mode(self):
        with patch.dict(os.environ, {"APP_ENV": "development", "DEV_COMPANY_ID": "42"}):
            self.assertEqual(get_development_company_id(), 42)

    def test_missing_and_invalid_environments_fail_closed(self):
        for environment in ("", "production", "staging", "developmnt"):
            with self.subTest(environment=environment), patch.dict(
                os.environ, {"APP_ENV": environment, "DEV_COMPANY_ID": "42"}
            ):
                with self.assertRaises(HTTPException) as error:
                    get_development_company_id()
                self.assertEqual(error.exception.status_code, 503)

    def test_invalid_company_configuration_is_rejected(self):
        for company in ("", "0", "-1", "not-a-number"):
            with self.subTest(company=company), patch.dict(
                os.environ, {"APP_ENV": "development", "DEV_COMPANY_ID": company}
            ):
                with self.assertRaises(HTTPException) as error:
                    get_development_company_id()
                self.assertEqual(error.exception.status_code, 503)

    def test_all_existing_tenant_routes_refuse_production_development_context(self):
        routes = [
            ("GET", "/company", None),
            ("GET", "/companies", None),
            ("GET", "/categories", None),
            ("GET", "/categories/42/emails", None),
            ("GET", "/emails", None),
            ("GET", "/emails/42", None),
            ("GET", "/emails/42/interpretation", None),
            ("POST", "/emails/42/interpretation", {
                "category_id": 42, "extracted_data": {},
                "classification_status": "classified",
            }),
            ("POST", "/emails/ingest", {
                "email_account_id": 42, "gmail_message_id": "test",
                "gmail_thread_id": "test", "sender": "test@example.test",
                "subject": "test", "body": "test",
                "received_at": "2026-09-28T00:00:00Z",
            }),
        ]
        with patch.dict(os.environ, {"APP_ENV": "production", "DEV_COMPANY_ID": "42"}), patch(
            "main.get_db_connection"
        ) as connect, TestClient(main.app) as client:
            for method, path, payload in routes:
                with self.subTest(path=path, method=method):
                    response = client.request(method, path, json=payload)
                    self.assertEqual(response.status_code, 503)
                    self.assertEqual(response.json(), {
                        "detail": "Authenticated company context is required."
                    })
            connect.assert_not_called()

    def test_client_cannot_override_development_tenant(self):
        with patch.dict(os.environ, {"APP_ENV": "development", "DEV_COMPANY_ID": "42"}), patch(
            "main.get_db_connection"
        ) as connect, TestClient(main.app) as client:
            cursor = connect.return_value.__enter__.return_value.cursor.return_value.__enter__.return_value
            cursor.fetchall.return_value = []
            response = client.get("/categories?company_id=99", headers={"X-Company-ID": "99"})
            self.assertEqual(response.status_code, 200)
            self.assertEqual(cursor.execute.call_args.args[1], (42,))

    def test_health_remains_available_without_tenant_configuration(self):
        with patch.dict(os.environ, {"APP_ENV": "production"}), TestClient(main.app) as client:
            self.assertEqual(client.get("/health").json(), {"status": "ok"})
