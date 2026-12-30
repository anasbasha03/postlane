"""Sending is always mocked; database changes stay in the disposable test DB."""
import os
import secrets
import unittest
from concurrent.futures import ThreadPoolExecutor
from threading import Event
from unittest.mock import patch
from uuid import uuid4

import psycopg
from fastapi import HTTPException
from fastapi.testclient import TestClient
from authentication import COOKIE, digest
from database import get_db_connection
from main import app


@unittest.skipUnless(os.getenv('AEI_ISOLATED_TEST_DB', '').startswith('aei_test_') and os.getenv('AEI_ISOLATED_TEST_DB') == os.getenv('DB_NAME'), 'Disposable test DB required')
class OutgoingTests(unittest.TestCase):
    def setUp(self):
        config = patch.dict(os.environ, AUTH_MODE='authenticated', APP_ENV='production', APP_ORIGIN='https://testserver',
            REPLY_MODE='n8n', CONNECTED_GMAIL_ACCOUNT_ID='1', N8N_SEND_URL='http://unused.invalid/send')
        config.start(); self.addCleanup(config.stop)
        self.client = TestClient(app, base_url='https://testserver'); self.addCleanup(self.client.close)
        self.token = secrets.token_urlsafe(32); self.csrf = secrets.token_urlsafe(32)
        self.headers = {'Origin': 'https://testserver', 'X-CSRF-Token': self.csrf}
        self.client.cookies.set(COOKIE, self.token)
        with get_db_connection() as c:
            c.execute("INSERT INTO auth_sessions(token_hash,user_id,csrf_hash,expires_at) VALUES (%s,1,%s,CURRENT_TIMESTAMP+INTERVAL '1 hour')", (digest(self.token), digest(self.csrf)))
            c.execute("UPDATE email_accounts SET email_address='sender@example.com' WHERE id=1")
        self.payload = dict(request_key=str(uuid4()), to=['to@example.com'], cc=['cc@example.com'], bcc=['hidden@example.com'], subject='Booking enquiry', body='Please send room rates.')

    def tearDown(self):
        with get_db_connection() as c:
            c.execute('DELETE FROM outgoing_messages')
            c.execute('DELETE FROM auth_sessions WHERE token_hash=%s', (digest(self.token),))
            c.execute("UPDATE email_accounts SET email_address='A@example.test' WHERE id=1")

    def post(self, payload=None):
        return self.client.post('/dashboard/messages', json=payload or self.payload, headers=self.headers)

    def test_send_and_repeat_use_one_delivery_with_cc_bcc(self):
        with patch('outgoing.call_workflow', return_value={'message_id': 'receipt'}) as send:
            first = self.post(); second = self.post()
        self.assertEqual(first.status_code, 200)
        self.assertEqual(first.json()['status'], 'sent')
        self.assertEqual(first.json()['id'], second.json()['id'])
        self.assertEqual(send.call_count, 1)
        sent = send.call_args.args[1]
        self.assertEqual(sent['bcc'], ['hidden@example.com'])
        self.assertEqual(sent['cc'], ['cc@example.com'])
        self.assertEqual(sent['account_address'], 'sender@example.com')
        self.assertNotIn('hidden@example.com', first.text)
        with get_db_connection() as c:
            self.assertEqual(c.execute('SELECT count(*) AS n FROM outgoing_messages').fetchone()['n'], 1)

    def test_request_key_cannot_be_reused_for_changed_recipients(self):
        with patch('outgoing.call_workflow', return_value={'message_id': 'receipt'}) as send:
            self.post()
            self.assertEqual(self.post(dict(self.payload, bcc=['other@example.com'])).status_code, 409)
        self.assertEqual(send.call_count, 1)

    def test_unknown_delivery_is_not_retried(self):
        with patch('outgoing.call_workflow', side_effect=HTTPException(502, 'private token upstream')) as send:
            first = self.post(); second = self.post()
        self.assertEqual(first.status_code, 502)
        self.assertNotIn('private token', first.text)
        self.assertEqual(second.json()['status'], 'unknown')
        self.assertEqual(send.call_count, 1)

    def test_invalid_receipt_stays_unknown(self):
        with patch('outgoing.call_workflow', return_value={}):
            self.assertEqual(self.post().status_code, 502)
        result = self.client.get('/dashboard/messages/' + self.payload['request_key'])
        self.assertEqual(result.json()['status'], 'unknown')

    def test_validation_rejects_injection_duplicates_and_client_company(self):
        invalid = [dict(to=[]), dict(to=['bad']), dict(to=['a@example.com\r\nBcc: b@example.com']),
            dict(subject='Subject\nBcc: hidden@example.com'), dict(body='  '), dict(subject='  '),
            dict(company_id=2), dict(email_account_id=2), dict(cc=['TO@example.com']), dict(to=['name <a@example.com>']),
            dict(bcc=[f'a{i}@example.com' for i in range(50)])]
        with patch('outgoing.call_workflow') as send:
            for change in invalid:
                with self.subTest(change=change):
                    self.assertEqual(self.post(dict(self.payload, **change)).status_code, 422)
            send.assert_not_called()

    def test_auth_and_csrf_required(self):
        self.assertEqual(self.client.post('/dashboard/messages', json=self.payload).status_code, 403)
        self.client.cookies.clear()
        with patch('outgoing.call_workflow') as send:
            self.assertEqual(self.post().status_code, 401)
            self.assertEqual(self.client.get('/dashboard/compose').status_code, 401)
            send.assert_not_called()

    def test_other_tenant_has_no_sender_or_delivery_access(self):
        with patch('outgoing.call_workflow', return_value={'message_id': 'receipt'}): self.post()
        with get_db_connection() as c:
            c.execute('UPDATE auth_sessions SET user_id=2 WHERE token_hash=%s', (digest(self.token),))
        self.assertEqual(self.client.get('/dashboard/compose').json(), {'available': False, 'sender': None})
        self.assertEqual(self.client.get('/dashboard/messages/' + self.payload['request_key']).status_code, 404)
        with patch('outgoing.call_workflow') as send:
            self.assertEqual(self.post().status_code, 503)
            send.assert_not_called()

    def test_configured_sender_and_disabled_workflow(self):
        self.assertEqual(self.client.get('/dashboard/compose').json()['sender'], 'sender@example.com')
        with patch.dict(os.environ, N8N_SEND_URL=''):
            self.assertFalse(self.client.get('/dashboard/compose').json()['available'])
            self.assertEqual(self.post().status_code, 503)

    def test_missing_status_is_404(self):
        self.assertEqual(self.client.get('/dashboard/messages/' + str(uuid4())).status_code, 404)

    def test_database_error_is_sanitized(self):
        with patch('outgoing.get_db_connection', side_effect=psycopg.OperationalError('secret SQL')):
            response = self.post()
        self.assertEqual(response.status_code, 503)
        self.assertNotIn('secret', response.text)

    def test_concurrent_duplicate_does_not_send_twice(self):
        entered, release = Event(), Event()
        def delivery(*args):
            entered.set()
            if not release.wait(10): raise AssertionError('Timed out')
            return {'message_id': 'receipt'}
        with patch('outgoing.call_workflow', side_effect=delivery) as send, ThreadPoolExecutor(max_workers=2) as pool:
            first = pool.submit(self.post)
            try:
                self.assertTrue(entered.wait(5))
                second = self.post()
                self.assertEqual(second.json()['status'], 'sending')
            finally:
                release.set()
            self.assertEqual(first.result().json()['status'], 'sent')
            self.assertEqual(send.call_count, 1)
