import os
import secrets
import unittest
from unittest.mock import patch

from fastapi.testclient import TestClient

from authentication import COOKIE, digest, hasher
from database import get_db_connection
from main import app


@unittest.skipUnless(os.getenv("AEI_ISOLATED_TEST_DB", "").startswith("aei_test_") and
                    os.getenv("AEI_ISOLATED_TEST_DB") == os.getenv("DB_NAME"),
                    "Run scripts/test_isolated.py; these fixtures never belong in the development DB.")
class AuthenticationTests(unittest.TestCase):
    def setUp(self):
        self.settings = patch.dict(os.environ, {"AUTH_MODE": "authenticated", "APP_ENV": "production", "APP_ORIGIN": "https://testserver"})
        self.settings.start()
        self.addCleanup(self.settings.stop)
        self.client = TestClient(app, base_url="https://testserver")
        self.addCleanup(self.client.close)
        self.password = secrets.token_urlsafe(20)
        with get_db_connection() as connection:
            connection.execute("DELETE FROM auth_login_limits")
            connection.execute("DELETE FROM auth_sessions")
            connection.execute("DELETE FROM user_credentials")
            connection.execute("DELETE FROM automation_credentials")
            for user_id in (1, 2):
                connection.execute("INSERT INTO user_credentials(user_id,login_name,password_hash) VALUES (%s,%s,%s)",
                                   (user_id, f"user{user_id}", hasher.hash(self.password)))

    def login(self, user=1):
        return self.client.post("/auth/login", headers={"Origin": "https://testserver"},
                                json={"login_name": f"user{user}", "password": self.password})

    def test_login_me_and_company_isolation(self):
        result = self.login()
        self.assertEqual(result.status_code, 200)
        self.assertIn("HttpOnly", result.headers["set-cookie"])
        self.assertIn("Secure", result.headers["set-cookie"])
        self.assertEqual(self.client.get("/auth/me").json()["company_id"], 1)
        self.assertEqual(self.client.get("/company?company_id=2").json()["id"], 1)
        self.assertEqual(self.client.get("/emails/2").status_code, 404)
        self.assertEqual(self.client.get("/categories/2/emails").status_code, 404)
        self.assertEqual([r["id"] for r in self.client.get("/emails").json()], [1])
        self.assertEqual(self.client.get("/emails/2/interpretation").status_code, 404)
        self.login(2)
        self.assertEqual([r["id"] for r in self.client.get("/emails").json()], [2])

    def test_bad_password_and_unknown_login_are_indistinguishable(self):
        bodies = []
        for name in ("user1", "absent"):
            response = self.client.post("/auth/login", headers={"Origin": "https://testserver"},
                                        json={"login_name": name, "password": "wrong"})
            self.assertEqual(response.status_code, 401)
            bodies.append(response.json())
        self.assertEqual(bodies[0], bodies[1])

    def test_logout_revokes_session_and_requires_csrf(self):
        csrf = self.login().json()["csrf_token"]
        token = self.client.cookies.get(COOKIE)
        self.assertEqual(self.client.post("/auth/logout", headers={"Origin": "https://testserver"}).status_code, 403)
        self.assertEqual(self.client.post("/auth/logout", headers={"Origin": "https://testserver", "X-CSRF-Token": csrf}).status_code, 204)
        self.client.cookies.set(COOKIE, token)
        self.assertEqual(self.client.get("/auth/me").status_code, 401)

    def test_expired_session_is_rejected(self):
        self.login()
        with get_db_connection() as connection:
            connection.execute("UPDATE auth_sessions SET created_at = CURRENT_TIMESTAMP - INTERVAL '2 days', expires_at = CURRENT_TIMESTAMP - INTERVAL '1 day'")
        self.assertEqual(self.client.get("/emails").status_code, 401)

    def test_login_rejects_cross_origin(self):
        response = self.client.post("/auth/login", headers={"Origin": "https://evil.example"},
                                    json={"login_name": "user1", "password": self.password})
        self.assertEqual(response.status_code, 403)

    def test_rate_limit(self):
        for attempt in range(11):
            response = self.client.post("/auth/login", headers={"Origin": "https://testserver"},
                                        json={"login_name": "user1", "password": "wrong"})
        self.assertEqual(response.status_code, 429)

    def test_session_mutation_cannot_access_other_company(self):
        csrf = self.login().json()["csrf_token"]
        headers = {"Origin": "https://testserver", "X-CSRF-Token": csrf}
        response = self.client.post("/emails/2/interpretation", headers=headers,
                                    json={"category_id": 1, "extracted_data": {}, "classification_status": "classified"})
        self.assertEqual(response.status_code, 404)
        response = self.client.post("/emails/1/interpretation", headers=headers,
                                    json={"category_id": 2, "extracted_data": {}, "classification_status": "classified"})
        self.assertEqual(response.status_code, 404)

    def test_workflow_scope_and_tenant_are_enforced(self):
        token = secrets.token_urlsafe(32)
        with get_db_connection() as connection:
            connection.execute("""INSERT INTO automation_credentials(token_hash,company_id,scopes,expires_at)
                VALUES (%s,1,ARRAY['interpretations:write'],CURRENT_TIMESTAMP + INTERVAL '1 day')""", (digest(token),))
        headers = {"Authorization": "Bearer " + token}
        self.assertEqual(self.client.get("/emails", headers=headers).status_code, 403)
        payload = {"category_id": 1, "extracted_data": {}, "classification_status": "classified"}
        self.assertEqual(self.client.post("/emails/2/interpretation", headers=headers, json=payload).status_code, 404)
        with get_db_connection() as connection:
            connection.execute("UPDATE automation_credentials SET revoked_at = CURRENT_TIMESTAMP")
        self.assertEqual(self.client.post("/emails/1/interpretation", headers=headers, json=payload).status_code, 401)

    def test_no_token_never_falls_back_to_development_company(self):
        self.assertEqual(self.client.get("/emails").status_code, 401)

    def test_invalid_login_payload_does_not_echo_password(self):
        response = self.client.post("/auth/login", headers={"Origin": "https://testserver"},
                                    json={"login_name": "user1", "password": "secret" * 300})
        self.assertEqual(response.status_code, 422)
        self.assertEqual(response.json(), {"detail": "Invalid login request."})

    def test_successful_workflow_write_and_insufficient_scope(self):
        token = secrets.token_urlsafe(32)
        with get_db_connection() as connection:
            connection.execute("""INSERT INTO automation_credentials(token_hash,company_id,scopes,expires_at)
                VALUES (%s,1,ARRAY['interpretations:write'],CURRENT_TIMESTAMP + INTERVAL '1 day')""", (digest(token),))
        headers = {"Authorization": "Bearer " + token}
        payload = {"category_id": 1, "extracted_data": {"test": True}, "classification_status": "classified"}
        try:
            response = self.client.post("/emails/1/interpretation", headers=headers, json=payload)
            self.assertEqual(response.status_code, 200)
            self.assertEqual(response.json()["email_id"], 1)
            ingestion = {"email_account_id": 1, "gmail_message_id": "not-inserted", "gmail_thread_id": "not-inserted",
                         "sender": "test@example.test", "subject": "Test", "body": "Test", "received_at": "2026-09-28T00:00:00Z"}
            self.assertEqual(self.client.post("/emails/ingest", headers=headers, json=ingestion).status_code, 403)
        finally:
            with get_db_connection() as connection:
                connection.execute("DELETE FROM ai_interpretations WHERE company_id=1 AND email_id=1")
