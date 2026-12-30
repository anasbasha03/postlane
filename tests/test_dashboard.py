"""Integration tests restricted to the disposable database created by the runner."""
import os
import secrets
import unittest
from unittest.mock import patch
from uuid import uuid4
import psycopg
from fastapi import HTTPException
from fastapi.testclient import TestClient
from authentication import COOKIE, digest
from database import get_db_connection
from main import app


@unittest.skipUnless(os.getenv('AEI_ISOLATED_TEST_DB','').startswith('aei_test_') and os.getenv('AEI_ISOLATED_TEST_DB')==os.getenv('DB_NAME'), 'Disposable test database required')
class DashboardTests(unittest.TestCase):
    def setUp(self):
        config=patch.dict(os.environ,AUTH_MODE='authenticated',APP_ENV='production',APP_ORIGIN='https://testserver',DEMO_MODE='true',REPLY_MODE='simulation')
        config.start(); self.addCleanup(config.stop)
        self.client=TestClient(app,base_url='https://testserver'); self.addCleanup(self.client.close)
        self.token=secrets.token_urlsafe(32); self.csrf=secrets.token_urlsafe(32)
        self.headers={'Origin':'https://testserver','X-CSRF-Token':self.csrf}
        with get_db_connection() as c:
            c.execute("INSERT INTO auth_sessions(token_hash,user_id,csrf_hash,expires_at) VALUES (%s,1,%s,CURRENT_TIMESTAMP+INTERVAL '1 hour')",(digest(self.token),digest(self.csrf)))
        self.client.cookies.set(COOKIE,self.token)

    def tearDown(self):
        with get_db_connection() as c:
            c.execute('DELETE FROM email_replies')
            c.execute('DELETE FROM ai_interpretations')
            c.execute('UPDATE emails SET category_id=company_id WHERE id IN (1,2)')
            c.execute("UPDATE email_accounts SET email_address='A@example.test' WHERE id=1")
            c.execute('DELETE FROM category_rules')
            c.execute('DELETE FROM categories WHERE id>2')
            c.execute('DELETE FROM auth_sessions WHERE token_hash=%s',(digest(self.token),))

    def post(self,path,payload):
        return self.client.post(path,json=payload,headers=self.headers)

    def test_auth_required_even_with_development_company(self):
        self.client.cookies.clear()
        with patch.dict(os.environ,AUTH_MODE='development',DEV_COMPANY_ID='1'):
            self.assertEqual(self.client.get('/dashboard/overview').status_code,401)

    def test_lists_and_search_are_tenant_scoped(self):
        overview=self.client.get('/dashboard/overview').json()
        self.assertEqual(overview['company']['id'],1)
        self.assertEqual([c['id'] for c in overview['categories']],[1])
        for query in ('','?company_id=2','?q=reservation','?category_id=1'):
            self.assertEqual([e['id'] for e in self.client.get('/dashboard/emails'+query).json()['items']],[1])
        self.assertEqual(self.client.get('/dashboard/emails?category_id=2').status_code,404)
        self.assertEqual(self.client.get('/dashboard/emails?q=absent').json()['total'],0)
        self.assertEqual(self.client.get('/dashboard/emails?page=0').status_code,422)

    def test_detail_and_reassignment_are_tenant_scoped(self):
        self.assertEqual(self.client.get('/dashboard/emails/1').json()['email']['id'],1)
        for eid in (2,999999):
            self.assertEqual(self.client.get(f'/dashboard/emails/{eid}').status_code,404)
            self.assertEqual(self.post(f'/dashboard/emails/{eid}/category',{'category_id':1}).status_code,404)
        self.assertEqual(self.post('/dashboard/emails/1/category',{'category_id':2}).status_code,404)
        self.assertEqual(self.post('/dashboard/emails/1/category',{'category_id':1}).status_code,200)

    def test_category_configuration_and_csrf(self):
        payload={'name':'Visas','description':'Visa requests','extraction_fields':['destination']}
        self.assertEqual(self.client.post('/dashboard/categories',json=payload).status_code,403)
        self.assertEqual(self.post('/dashboard/categories',payload).status_code,201)
        self.assertEqual(self.post('/dashboard/categories',payload).status_code,409)
        self.assertEqual(self.post('/dashboard/categories',dict(payload,company_id=2)).status_code,422)

    def test_classification_is_external_validated_and_tenant_scoped(self):
        result={'category_id':1,'extracted_data':{'hotel_name':'Test'},'classification_status':'classified'}
        with patch('dashboard.call_workflow',return_value=result) as call:
            self.assertEqual(self.post('/dashboard/emails/2/classify',{}).status_code,404)
            call.assert_not_called()
            self.assertEqual(self.post('/dashboard/emails/1/classify',{}).status_code,200)
            self.assertEqual(call.call_args.args[1]['email']['company_id'],1)
        for invalid in (dict(result,category_id=2),dict(result,classification_status='unknown'),dict(result,extracted_data=[])):
            with patch('dashboard.call_workflow',return_value=invalid):
                self.assertEqual(self.post('/dashboard/emails/1/classify',{}).status_code,502)

    def test_ai_category_and_needs_review_drive_dashboard_without_modifying_original(self):
        with get_db_connection() as c: c.execute('UPDATE emails SET category_id=NULL WHERE id=1')
        with patch('dashboard.call_workflow',return_value={'category_id':1,'extracted_data':{},'classification_status':'needs_review'}):
            self.post('/dashboard/emails/1/classify',{})
        self.assertEqual(self.client.get('/dashboard/emails?view=review').json()['total'],1)
        self.assertEqual(self.client.get('/dashboard/emails?category_id=1').json()['total'],0)
        with get_db_connection() as c:
            row=c.execute('SELECT body,category_id FROM emails WHERE id=1').fetchone()
            self.assertIsNone(row['category_id']); self.assertEqual(row['body'],'Synthetic body')

    def test_reply_idempotency_and_isolation(self):
        payload={'body':'Thank you','request_key':str(uuid4())}
        self.assertEqual(self.post('/dashboard/emails/2/reply',payload).status_code,404)
        first=self.post('/dashboard/emails/1/reply',payload).json()
        second=self.post('/dashboard/emails/1/reply',payload).json()
        self.assertEqual(first['status'],'simulated'); self.assertEqual(first['id'],second['id'])
        self.assertEqual(self.post('/dashboard/emails/1/reply',dict(payload,body='Changed')).status_code,409)
        self.assertEqual(len(self.client.get('/dashboard/emails/1').json()['replies']),1)

    def test_real_sending_blocked_for_sample_emails(self):
        with patch.dict(os.environ,REPLY_MODE='n8n'), patch('dashboard.call_workflow') as call:
            self.assertEqual(self.post('/dashboard/emails/1/reply',{'body':'Hello','request_key':str(uuid4())}).status_code,422)
            call.assert_not_called()

    def test_database_error_is_sanitized(self):
        with patch('dashboard.get_db_connection',side_effect=psycopg.OperationalError('private password SQL text')):
            result=self.client.get('/dashboard/overview')
        self.assertEqual(result.status_code,503)
        self.assertNotIn('password',result.text)

    def test_unconfirmed_reply_is_not_resent(self):
        with get_db_connection() as c:
            c.execute("UPDATE email_accounts SET email_address='authorized@example.com' WHERE id=1")
        payload={'body':'Confirmed demo reply','request_key':str(uuid4())}
        with patch.dict(os.environ,REPLY_MODE='n8n',CONNECTED_GMAIL_ACCOUNT_ID='1'), patch('dashboard.call_workflow',side_effect=HTTPException(502,'private upstream details')) as send:
            first=self.post('/dashboard/emails/1/reply',payload)
            self.assertEqual(first.status_code,502)
            self.assertNotIn('private upstream',first.text)
            second=self.post('/dashboard/emails/1/reply',payload)
            self.assertEqual(second.json()['status'],'unknown')
            self.assertEqual(send.call_count,1)

    def test_confirmed_reply_is_recorded_once(self):
        with get_db_connection() as c:
            c.execute("UPDATE email_accounts SET email_address='authorized@example.com' WHERE id=1")
        payload={'body':'Thanks','request_key':str(uuid4())}
        with patch.dict(os.environ,REPLY_MODE='n8n',CONNECTED_GMAIL_ACCOUNT_ID='1'), patch('dashboard.call_workflow',return_value={'message_id':'provider-receipt'}) as send:
            first=self.post('/dashboard/emails/1/reply',payload)
            second=self.post('/dashboard/emails/1/reply',payload)
        self.assertEqual(first.json()['status'],'sent')
        self.assertEqual(first.json()['id'],second.json()['id'])
        self.assertEqual(send.call_count,1)

    def test_other_account_cannot_use_connected_gmail_sender(self):
        with get_db_connection() as c:
            c.execute("UPDATE email_accounts SET email_address='authorized@example.com' WHERE id=1")
        with patch.dict(os.environ,REPLY_MODE='n8n',CONNECTED_GMAIL_ACCOUNT_ID='2'),patch('dashboard.call_workflow') as send:
            self.assertEqual(self.post('/dashboard/emails/1/reply',{'body':'Hello','request_key':str(uuid4())}).status_code,503)
            send.assert_not_called()

    def test_existing_routes_remain_available_and_security_headers(self):
        for path in ('/health','/emails','/categories','/emails/1','/categories/1/emails'):
            self.assertEqual(self.client.get(path).status_code,200)
        self.assertEqual(self.client.get('/dashboard/overview').headers['Cache-Control'],'no-store')

    def test_workspace_returns_matching_counts(self):
        response=self.client.get('/dashboard/workspace')
        self.assertEqual(response.status_code,200)
        result=response.json()
        self.assertEqual(result['overview']['counts']['total'],result['mail']['total'])
        self.assertEqual([e['id'] for e in result['mail']['items']],[1])

    def test_category_edit_and_delete_unused(self):
        payload={'name':'New category','description':'Only visa enquiries','extraction_fields':['destination']}
        category=self.post('/dashboard/categories',payload).json()['id']
        result=self.client.put(f'/dashboard/categories/{category}',headers=self.headers,json=dict(payload,name='Visa enquiry'))
        self.assertEqual(result.status_code,200)
        self.assertEqual(self.client.delete(f'/dashboard/categories/{category}',headers=self.headers).status_code,200)
        self.assertEqual(self.client.delete('/dashboard/categories/1',headers=self.headers).status_code,409)
        self.assertEqual(self.client.delete('/dashboard/categories/2',headers=self.headers).status_code,404)

    def test_archive_preserves_history_and_blocks_new_assignments(self):
        self.assertEqual(self.post('/dashboard/categories/1/archive',{'archived':True}).status_code,200)
        self.assertTrue(self.client.get('/dashboard/overview').json()['categories'][0]['archived_at'])
        self.assertEqual(self.client.get('/dashboard/emails?category_id=1').json()['total'],1)
        self.assertEqual(self.post('/dashboard/emails/1/category',{'category_id':1}).status_code,409)
        with patch('dashboard.call_workflow') as call:
            self.assertEqual(self.post('/dashboard/emails/1/classify',{}).status_code,409)
            call.assert_not_called()
        self.assertEqual(self.post('/dashboard/categories/1/archive',{'archived':False}).status_code,200)
        self.assertEqual(self.post('/dashboard/emails/1/category',{'category_id':1}).status_code,200)

    def test_category_management_requires_admin_csrf_and_tenant(self):
        self.assertEqual(self.client.post('/dashboard/categories/1/archive',json={'archived':True}).status_code,403)
        self.assertEqual(self.post('/dashboard/categories/2/archive',{'archived':True}).status_code,404)
        with patch('dashboard.require_owner',side_effect=HTTPException(403,'Company administrator access is required.')):
            self.assertEqual(self.post('/dashboard/categories/1/archive',{'archived':True}).status_code,403)
            self.assertEqual(self.client.delete('/dashboard/categories/1',headers=self.headers).status_code,403)

    def test_classifier_receives_bounded_tenant_conversation(self):
        result={'category_id':1,'extracted_data':{},'classification_status':'classified'}
        with patch('dashboard.call_workflow',return_value=result) as call:
            self.assertEqual(self.post('/dashboard/emails/1/classify',{}).status_code,200)
            sent=call.call_args.args[1]
            self.assertEqual(sent['conversation'],[])  # selected email is sent only once
            self.assertLessEqual(len(sent['conversation']),2)
            self.assertLessEqual(len(sent['email']['body']),8000)
            self.assertNotIn(2,[c['id'] for c in sent['categories']])

    def test_archived_category_excluded_from_classifier_input(self):
        category=self.post('/dashboard/categories',{'name':'Old category'}).json()['id']
        self.post(f'/dashboard/categories/{category}/archive',{'archived':True})
        with patch('dashboard.call_workflow',return_value={'category_id':1,'extracted_data':{},'classification_status':'classified'}) as call:
            self.assertEqual(self.post('/dashboard/emails/1/classify',{}).status_code,200)
            self.assertNotIn(category,[c['id'] for c in call.call_args.args[1]['categories']])

    def test_staff_cannot_manage_categories(self):
        with get_db_connection() as c: c.execute("UPDATE users SET role='staff' WHERE id=1")
        try:
            self.assertEqual(self.post('/dashboard/categories/1/archive',{'archived':True}).status_code,403)
            self.assertEqual(self.client.put('/dashboard/categories/1',headers=self.headers,json={'name':'Changed'}).status_code,403)
            self.assertEqual(self.client.delete('/dashboard/categories/1',headers=self.headers).status_code,403)
        finally:
            with get_db_connection() as c: c.execute("UPDATE users SET role='owner' WHERE id=1")

    def test_archive_during_analysis_cannot_be_saved_as_new_assignment(self):
        def archive_during_call(*args):
            self.post('/dashboard/categories/1/archive',{'archived':True})
            return {'category_id':1,'extracted_data':{},'classification_status':'classified'}
        with patch('dashboard.call_workflow',side_effect=archive_during_call):
            self.assertEqual(self.post('/dashboard/emails/1/classify',{}).status_code,409)

    def test_large_message_is_bounded_without_altering_original(self):
        with get_db_connection() as c: c.execute('UPDATE emails SET body=%s WHERE id=1',('X'*50000,))
        try:
            with patch('dashboard.call_workflow',return_value={'category_id':1,'extracted_data':{},'classification_status':'classified'}) as call:
                self.assertEqual(self.post('/dashboard/emails/1/classify',{}).status_code,200)
                self.assertEqual(len(call.call_args.args[1]['email']['body']),8000)
                self.assertEqual(call.call_args.args[1]['conversation'],[])
            with get_db_connection() as c: self.assertEqual(c.execute('SELECT length(body) AS n FROM emails WHERE id=1').fetchone()['n'],50000)
        finally:
            with get_db_connection() as c: c.execute("UPDATE emails SET body='Synthetic body' WHERE id=1")
