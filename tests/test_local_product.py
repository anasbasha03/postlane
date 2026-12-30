import base64
from datetime import datetime,timedelta,timezone
import os
import secrets
import tempfile
import unittest
from unittest.mock import patch
from uuid import uuid4
from fastapi import HTTPException
from fastapi.testclient import TestClient
from authentication import COOKIE,digest
from database import get_db_connection
from main import app
from gmail_provider import ProviderError
from sync_engine import discover,enqueue,process_one
from ingestion import ingest_email
from mail_normalization import normalize_gmail
from dashboard import classify_for_company
from installation import ai_processing_paused,validate_runtime
from local_config import crypt
from migrations import migrate


def message(mid='new-message',labels=None):
    return dict(id=mid,threadId='thread-'+mid,internalDate=str(int(datetime.now(timezone.utc).timestamp()*1000)),labelIds=labels or ['INBOX','UNREAD'],
        payload={'mimeType':'multipart/mixed','headers':[{'name':'From','value':'Guest <guest@example.com>'},{'name':'To','value':'A@example.test'},{'name':'Subject','value':'Hotel booking'}],
        'parts':[{'mimeType':'text/plain','body':{'data':base64.urlsafe_b64encode(b'Original booking body').decode()}},
        {'mimeType':'application/pdf','filename':'booking.pdf','body':{'attachmentId':'attachment-id','size':200}}]})


@unittest.skipUnless(os.getenv('AEI_ISOLATED_TEST_DB','').startswith('aei_test_') and os.getenv('AEI_ISOLATED_TEST_DB')==os.getenv('DB_NAME'),'Disposable database required')
class LocalProductFixture(unittest.TestCase):
    def setUp(self):
        self.client=TestClient(app,base_url='https://testserver');self.addCleanup(self.client.close)
        self.config=patch.dict(os.environ,AUTH_MODE='authenticated',APP_ORIGIN='https://testserver',LOCAL_COMPANY_ID='')
        self.config.start();self.addCleanup(self.config.stop)
        self.token=secrets.token_urlsafe(32);self.csrf=secrets.token_urlsafe(32)
        self.client.cookies.set(COOKIE,self.token)
        self.headers={'Origin':'https://testserver','X-CSRF-Token':self.csrf}
        with get_db_connection() as c:
            c.execute("INSERT INTO auth_sessions(token_hash,user_id,csrf_hash,expires_at) VALUES (%s,1,%s,CURRENT_TIMESTAMP+INTERVAL '1 hour')",(digest(self.token),digest(self.csrf)))
            c.execute("INSERT INTO mailbox_sync(company_id,email_account_id,enabled,initial_since) VALUES (1,1,TRUE,CURRENT_TIMESTAMP-INTERVAL '2 days')")
    def tearDown(self):
        with get_db_connection() as c:
            c.execute('DELETE FROM processing_jobs');c.execute('DELETE FROM mailbox_sync');c.execute('DELETE FROM local_settings')
            c.execute('DELETE FROM ai_interpretations');c.execute('DELETE FROM emails WHERE id>2');c.execute('DELETE FROM threads WHERE id>2')
            c.execute('DELETE FROM category_rules WHERE category_id>2');c.execute('DELETE FROM categories WHERE id>2')
            c.execute('DELETE FROM auth_sessions WHERE token_hash=%s',(digest(self.token),))
    def state(self):
        with get_db_connection() as c:return c.execute('SELECT * FROM mailbox_sync WHERE email_account_id=1').fetchone()
    def ready(self):
        with get_db_connection() as c:c.execute('UPDATE mailbox_sync SET next_sync_at=CURRENT_TIMESTAMP')
    def seed_job(self,mid='new-message',kind='ingest'):
        with get_db_connection() as c:enqueue(c,1,1,mid,kind)
    def provider(self,operation,**args):
        if operation=='profile':return {'emailAddress':'A@example.test','historyId':'100'}
        if operation=='list':return {'messages':[{'id':'new-message'}]}
        if operation=='history':return {'historyId':'110','history':[{'messagesAdded':[{'message':{'id':'overnight-message'}}]}]}
        return message(args['message_id'])


class LocalProductTests(LocalProductFixture):
    def test_catchup_after_restart_persists_history_and_deduplicates(self):
        discover(1,self.provider)
        self.assertEqual(self.state()['history_id'],'100')
        self.ready();discover(1,self.provider)
        self.assertEqual(self.state()['history_id'],'110')
        self.assertIsNotNone(self.state()['last_success_at'])
        self.ready();discover(1,self.provider)
        with get_db_connection() as c:
            self.assertEqual(c.execute('SELECT count(*) n FROM processing_jobs').fetchone()['n'],2)
        process_one(self.provider,classifier=lambda *args:None)
        process_one(self.provider,classifier=lambda *args:None)
        with get_db_connection() as c:
            self.assertEqual(c.execute('SELECT count(*) n FROM emails WHERE id>2').fetchone()['n'],2)

    def test_paginated_full_sync_does_not_advance_early(self):
        def provider(operation,**args):
            if operation=='list' and not args.get('page_token'):return {'messages':[{'id':'page-one'}],'nextPageToken':'page-2'}
            return self.provider(operation,**args)
        discover(1,provider)
        self.assertIsNone(self.state()['history_id']);self.assertEqual(self.state()['page_token'],'page-2')
        discover(1,provider)
        self.assertEqual(self.state()['history_id'],'100');self.assertIsNone(self.state()['page_token'])

    def test_history_expiration_falls_back_without_discarding_jobs(self):
        discover(1,self.provider);self.ready()
        def provider(operation,**args):
            if operation=='history':raise ProviderError(404)
            return self.provider(operation,**args)
        discover(1,provider)
        self.assertIsNone(self.state()['history_id'])
        discover(1,self.provider)
        self.assertEqual(self.state()['history_id'],'100')

    def test_provider_failure_keeps_checkpoint_and_reports_reconnect(self):
        discover(1,self.provider);self.ready()
        discover(1,lambda *a,**k:(_ for _ in ()).throw(ProviderError(401,'Reconnect Gmail.')))
        state=self.state();self.assertEqual(state['history_id'],'100');self.assertEqual(state['connection_status'],'reconnect_needed')

    def test_failed_discovery_transaction_does_not_advance(self):
        with patch('sync_engine.enqueue',side_effect=RuntimeError('failure')):
            with self.assertRaises(RuntimeError):discover(1,self.provider)
        self.assertIsNone(self.state()['history_id'])

    def test_spam_is_deterministic_and_normal_mail_cannot_choose_it(self):
        with get_db_connection() as c:
            spam=ingest_email(c,1,normalize_gmail(message('spam-message',['SPAM']),1)).email_id
            normal=ingest_email(c,1,normalize_gmail(message('normal-message'),1)).email_id
        with patch('dashboard.call_workflow') as ai:
            result=classify_for_company(spam,1)
            ai.assert_not_called()
        with patch('dashboard.call_workflow',return_value={'category_id':result.category_id,'extracted_data':{},'classification_status':'classified'}) as ai:
            with self.assertRaises(HTTPException):classify_for_company(normal,1)
            self.assertNotIn(result.category_id,[x['id'] for x in ai.call_args.args[1]['categories']])
        response=self.client.post(f'/emails/{normal}/interpretation',json={'category_id':result.category_id,'extracted_data':{},'classification_status':'classified'},headers=self.headers)
        self.assertEqual(response.status_code,404)
        for path,body in [(f'/dashboard/categories/{result.category_id}/archive',{'archived':True}),
                          (f'/dashboard/emails/{normal}/category',{'category_id':result.category_id})]:
            self.assertEqual(self.client.post(path,json=body,headers=self.headers).status_code,409)

    def test_original_body_and_attachment_metadata_preserved_on_repeat(self):
        payload=normalize_gmail(message(),1)
        with get_db_connection() as c:
            first=ingest_email(c,1,payload)
            payload.body='Changed';payload.provider_labels=['SPAM'];payload.is_unread=False
            second=ingest_email(c,1,payload)
            row=c.execute('SELECT * FROM emails WHERE id=%s',(first.email_id,)).fetchone()
            count=c.execute('SELECT count(*) n FROM attachments WHERE email_id=%s',(first.email_id,)).fetchone()['n']
        self.assertEqual(first.email_id,second.email_id);self.assertEqual(row['body'],'Original booking body');self.assertTrue(row['provider_spam']);self.assertEqual(count,1)

    def test_message_ids_are_scoped_to_account(self):
        with get_db_connection() as c:
            first=ingest_email(c,1,normalize_gmail(message(),1))
            second=ingest_email(c,2,normalize_gmail(message(),2))
        self.assertNotEqual(first.email_id,second.email_id)

    def test_failed_ai_keeps_email_and_requires_manual_retry_after_one_attempt(self):
        self.seed_job();process_one(self.provider)
        with patch('sync_engine.pause_ai_after_failure') as pause:
            process_one(self.provider,classifier=lambda *a:(_ for _ in ()).throw(HTTPException(502,'secret details')))
            pause.assert_called_once()
            self.assertFalse(process_one(self.provider))
        with get_db_connection() as c:
            job=c.execute("SELECT * FROM processing_jobs WHERE kind='classify'").fetchone()
            self.assertEqual(job['status'],'failed');self.assertNotIn('secret',job['last_error'])
            self.assertEqual(job['attempts'],1)
            self.assertEqual(c.execute('SELECT count(*) n FROM emails WHERE id>2').fetchone()['n'],1)
        result=self.client.post(f"/dashboard/jobs/{job['id']}/retry",headers=self.headers)
        self.assertEqual(result.status_code,200)
        process_one(self.provider,classifier=lambda *a:None)
        with get_db_connection() as c:self.assertEqual(c.execute('SELECT status FROM processing_jobs WHERE id=%s',(job['id'],)).fetchone()['status'],'done')

    def test_abandoned_job_lease_is_reclaimed(self):
        self.seed_job()
        with get_db_connection() as c:c.execute("UPDATE processing_jobs SET status='running',locked_until=CURRENT_TIMESTAMP-INTERVAL '1 minute'")
        self.assertTrue(process_one(self.provider))

    def test_new_event_during_processing_is_not_lost(self):
        self.seed_job()
        def provider(operation,**args):
            if operation=='get':
                with get_db_connection() as c:enqueue(c,1,1,'new-message','ingest',refresh=True)
            return self.provider(operation,**args)
        process_one(provider)
        with get_db_connection() as c:self.assertEqual(c.execute("SELECT status FROM processing_jobs WHERE kind='ingest'").fetchone()['status'],'pending')

    def test_mail_before_configured_start_is_skipped(self):
        self.seed_job()
        old=message();old['internalDate']='1000000000'
        process_one(lambda operation,**k: self.provider(operation,**k) if operation=='profile' else old)
        with get_db_connection() as c:self.assertEqual(c.execute('SELECT count(*) n FROM emails WHERE id>2').fetchone()['n'],0)

    def test_migration_is_repeatable_and_preserves_records(self):
        with get_db_connection() as c:
            migrate(c);migrate(c)
            self.assertEqual(c.execute('SELECT count(*) n FROM schema_migrations').fetchone()['n'],6)
            self.assertEqual(c.execute('SELECT count(*) n FROM emails').fetchone()['n'],2)

    def test_system_status_and_cross_company_retry(self):
        with patch('operations.urlopen',side_effect=OSError):
            result=self.client.get('/dashboard/system')
        self.assertEqual(result.status_code,200);self.assertEqual(result.json()['n8n'],'unavailable')
        self.assertEqual(len(result.json()['accounts']),1)
        self.assertEqual(self.client.post('/dashboard/mailbox/2/sync',headers=self.headers).status_code,404)
        self.assertEqual(self.client.get('/health/ready').status_code,200)

    def test_connect_uses_verified_profile_and_retains_checkpoint(self):
        discover(1,self.provider)
        with patch('operations.gmail',return_value={'emailAddress':'A@example.test'}):
            result=self.client.post('/dashboard/mailbox/connect',json={'email_address':'A@example.test','mode':'days','days':7},headers=self.headers)
        self.assertEqual(result.status_code,200)
        self.assertEqual(self.state()['history_id'],'100')
        with patch('operations.gmail',return_value={'emailAddress':'B@example.test'}):
            result=self.client.post('/dashboard/mailbox/connect',json={'email_address':'A@example.test'},headers=self.headers)
        self.assertEqual(result.status_code,409)
        self.assertEqual(self.state()['history_id'],'100')
        result=self.client.post('/dashboard/mailbox/connect',json={'email_address':'A@example.test','company_id':2},headers=self.headers)
        self.assertEqual(result.status_code,422)

    def test_rescan_retains_mail_and_rejects_other_company(self):
        discover(1,self.provider)
        body={'email_address':'A@example.test','mode':'days','days':14}
        self.assertEqual(self.client.post('/dashboard/mailbox/2/rescan',json=body,headers=self.headers).status_code,404)
        self.assertEqual(self.client.post('/dashboard/mailbox/1/rescan',json=body,headers=self.headers).status_code,200)
        self.assertIsNone(self.state()['history_id'])
        with get_db_connection() as c:
            self.assertEqual(c.execute('SELECT count(*) n FROM emails').fetchone()['n'],2)

    def test_legacy_spam_choice_cannot_put_normal_mail_in_provider_spam(self):
        from system_categories import spam_category
        with get_db_connection() as c:
            sid=spam_category(c,1)
            eid=ingest_email(c,1,normalize_gmail(message('legacy-spam'),1)).email_id
            # Simulate an old semantic Spam/manual decision without changing provider labels.
            c.execute('UPDATE emails SET category_id=%s WHERE id=%s',(sid,eid))
            c.execute("INSERT INTO ai_interpretations(company_id,email_id,category_id,extracted_data,classification_status) VALUES (1,%s,%s,'{}','classified')",(eid,sid))
        rows=self.client.get('/dashboard/emails?view=pending').json()['items']
        row=next(x for x in rows if x['id']==eid)
        self.assertIsNone(row['category']);self.assertEqual(row['classification_status'],'pending')
        self.assertEqual(self.client.get(f'/dashboard/emails?category_id={sid}').json()['total'],0)
        with get_db_connection() as c:
            self.assertEqual(c.execute('SELECT category_id FROM emails WHERE id=%s',(eid,)).fetchone()['category_id'],sid)

    def test_partial_legacy_schema_is_refused_without_changes(self):
        with get_db_connection() as c:
            c.execute('DELETE FROM schema_migrations')
            c.execute('ALTER TABLE categories RENAME TO categories_temporarily_missing')
            with self.assertRaisesRegex(RuntimeError,'Partial legacy schema'):
                migrate(c)
            c.rollback()
        with get_db_connection() as c:
            self.assertEqual(c.execute('SELECT count(*) n FROM categories').fetchone()['n'],2)

    def test_known_ai_failure_is_visible_without_provider_error_details(self):
        with patch('dashboard.call_workflow',return_value={'workflow_error':'anthropic_credit'}):
            response=self.client.post('/dashboard/emails/1/classify',headers=self.headers)
        self.assertEqual(response.status_code,503)
        self.assertIn('credits',response.json()['detail'])

    def test_paused_ai_keeps_ingesting_without_claiming_paid_jobs(self):
        self.seed_job()
        with patch('sync_engine.ai_processing_paused',return_value=True),patch('dashboard.call_workflow') as ai:
            self.assertTrue(process_one(self.provider))
            self.assertFalse(process_one(self.provider))
            ai.assert_not_called()
        with get_db_connection() as c:
            job=c.execute("SELECT status,attempts FROM processing_jobs WHERE kind='classify'").fetchone()
            self.assertEqual(job,{'status':'pending','attempts':0})
            self.assertEqual(c.execute('SELECT count(*) n FROM emails WHERE id>2').fetchone()['n'],1)

    def test_paused_ai_still_organizes_provider_spam_without_model_calls(self):
        self.seed_job('paused-spam')
        def provider(operation,**kwargs):
            return self.provider(operation,**kwargs) if operation=='profile' else message('paused-spam',['SPAM'])
        with patch('sync_engine.ai_processing_paused',return_value=True),patch('dashboard.ai_processing_paused',return_value=True),patch('dashboard.call_workflow') as ai:
            self.assertTrue(process_one(provider))
            self.assertTrue(process_one(provider))
            ai.assert_not_called()
        with get_db_connection() as c:
            row=c.execute("SELECT c.system_role FROM ai_interpretations i JOIN emails e ON e.id=i.email_id JOIN categories c ON c.id=i.category_id AND c.company_id=i.company_id WHERE e.gmail_message_id='paused-spam'").fetchone()
            self.assertEqual(row['system_role'],'spam')

    def test_paused_manual_analysis_is_safe_and_does_not_call_model(self):
        with patch('dashboard.ai_processing_paused',return_value=True),patch('dashboard.call_workflow') as ai:
            response=self.client.post('/dashboard/emails/1/classify',headers=self.headers)
            self.assertEqual(response.status_code,503)
            self.assertIn('paused',response.json()['detail'].lower())
            ai.assert_not_called()

    def test_ai_pause_setting_preserves_protected_config_and_checks_csrf(self):
        settings={'DB_NAME':'fixture-only','AUTOMATION_TOKEN':'fixture-secret','AI_PROCESSING_PAUSED':'false',
            'AI_AUTOMATIC_SINCE':'2026-10-04T12:00:00+00:00'}
        with patch.dict(os.environ,LOCAL_COMPANY_ID='1',POSTLANE_DATA_DIR='fixture-only'),patch('local_config.read_config',return_value=dict(settings)),patch('local_config.save_config') as save:
            self.assertEqual(self.client.post('/dashboard/ai/processing',json={'paused':True}).status_code,403)
            self.assertEqual(self.client.post('/dashboard/ai/processing',json={'paused':True,'company_id':2},headers=self.headers).status_code,422)
            save.assert_not_called()
            response=self.client.post('/dashboard/ai/processing',json={'paused':True},headers=self.headers)
            self.assertEqual(response.status_code,200)
            self.assertTrue(response.json()['ai_processing_paused'])
            save.assert_called_once_with('fixture-only',{**settings,'AI_PROCESSING_PAUSED':'true'})
            self.assertNotIn('fixture-secret',response.text)

    def test_ai_pause_cannot_control_another_installation(self):
        with patch.dict(os.environ,LOCAL_COMPANY_ID='2',POSTLANE_DATA_DIR='fixture-only'),patch('local_config.save_config') as save:
            # Authentication already rejects a session outside the configured company.
            self.assertEqual(self.client.post('/dashboard/ai/processing',json={'paused':True},headers=self.headers).status_code,401)
            save.assert_not_called()
        with patch.dict(os.environ,LOCAL_COMPANY_ID='',POSTLANE_DATA_DIR='fixture-only'),patch('local_config.save_config') as save:
            self.assertEqual(self.client.post('/dashboard/ai/processing',json={'paused':True},headers=self.headers).status_code,404)
            save.assert_not_called()

    def test_ai_pause_settings_failure_does_not_expose_details(self):
        with patch.dict(os.environ,LOCAL_COMPANY_ID='1',POSTLANE_DATA_DIR='fixture-only'),patch('local_config.read_config',side_effect=OSError('private configuration details')):
            response=self.client.post('/dashboard/ai/processing',json={'paused':True},headers=self.headers)
            self.assertEqual(response.status_code,503)
            self.assertNotIn('private configuration details',response.text)

    def test_staff_cannot_pause_installation_ai_processing(self):
        with get_db_connection() as c:c.execute("UPDATE users SET role='staff' WHERE id=1")
        try:
            with patch.dict(os.environ,LOCAL_COMPANY_ID='1',POSTLANE_DATA_DIR='fixture-only'),patch('local_config.save_config') as save:
                self.assertEqual(self.client.post('/dashboard/ai/processing',json={'paused':True},headers=self.headers).status_code,403)
                save.assert_not_called()
        finally:
            with get_db_connection() as c:c.execute("UPDATE users SET role='owner' WHERE id=1")

    def test_history_page_failure_preserves_progress_until_retry(self):
        discover(1,self.provider);self.ready()
        def provider(operation,**args):
            if operation=='history' and not args.get('page_token'):
                return {'historyId':'200','nextPageToken':'history-page-2','history':[{'messagesAdded':[{'message':{'id':'page-message'}}]}]}
            if operation=='history':raise ProviderError(503)
            return self.provider(operation,**args)
        discover(1,provider);discover(1,provider)
        self.assertEqual(self.state()['history_id'],'100');self.assertEqual(self.state()['page_token'],'history-page-2')
        self.ready();discover(1,self.provider)
        self.assertIsNone(self.state()['page_token']);self.assertEqual(self.state()['history_id'],'110')

    def test_removing_provider_spam_does_not_restart_paid_classification(self):
        self.seed_job('spam-to-inbox')
        def provider(operation,**kwargs):
            return self.provider(operation,**kwargs) if operation=='profile' else message('spam-to-inbox',['SPAM'])
        process_one(provider,classifier=lambda *a:None)
        process_one(provider,classifier=lambda *a:None)
        with get_db_connection() as c:enqueue(c,1,1,'spam-to-inbox','ingest',refresh=True)
        process_one(self.provider,classifier=lambda *a:None)
        with get_db_connection() as c:
            self.assertFalse(c.execute("SELECT provider_spam FROM emails WHERE gmail_message_id='spam-to-inbox'").fetchone()['provider_spam'])
            # A label change must never reset the paid-attempt allowance.
            self.assertEqual(c.execute("SELECT status FROM processing_jobs WHERE kind='classify'").fetchone()['status'],'done')

    def test_customer_user_provisioning_and_reset_revoke_sessions(self):
        from scripts import auth_admin
        from authentication import hasher
        name='local-'+uuid4().hex
        first_password='temporary-fixture-password-1';second_password='temporary-fixture-password-2'
        uid=None
        try:
            with patch.dict(os.environ,LOCAL_COMPANY_ID='1'),patch('sys.argv',['auth_admin','create-user','--login-name',name,'--name','Local fixture','--role','staff']),patch('scripts.auth_admin.getpass',side_effect=[first_password,first_password]):
                auth_admin.main()
            with get_db_connection() as c:
                user=c.execute('SELECT u.id,u.company_id,u.role,c.password_hash FROM users u JOIN user_credentials c ON c.user_id=u.id WHERE c.login_name=%s',(name,)).fetchone()
                uid=user['id'];self.assertEqual(user['company_id'],1);self.assertEqual(user['role'],'staff')
                self.assertTrue(hasher.verify(user['password_hash'],first_password))
                c.execute("INSERT INTO auth_sessions(token_hash,user_id,csrf_hash,expires_at) VALUES (%s,%s,%s,CURRENT_TIMESTAMP+INTERVAL '1 hour')",(digest('fixture-session-'+name),uid,digest('fixture-csrf')))
            with patch.dict(os.environ,LOCAL_COMPANY_ID='1'),patch('sys.argv',['auth_admin','reset-password','--login-name',name]),patch('scripts.auth_admin.getpass',side_effect=[second_password,second_password]):
                auth_admin.main()
            with get_db_connection() as c:
                self.assertTrue(hasher.verify(c.execute('SELECT password_hash FROM user_credentials WHERE user_id=%s',(uid,)).fetchone()['password_hash'],second_password))
                self.assertIsNotNone(c.execute('SELECT revoked_at FROM auth_sessions WHERE user_id=%s',(uid,)).fetchone()['revoked_at'])
        finally:
            if uid:
                with get_db_connection() as c:c.execute('DELETE FROM users WHERE id=%s AND company_id=1',(uid,))

    def test_customer_password_reset_cannot_change_other_company_user(self):
        from scripts import auth_admin
        from authentication import hasher
        name='other-local-'+uuid4().hex;password='fixture-password-other-company'
        with get_db_connection() as c:
            uid=c.execute("INSERT INTO users(company_id,name,email,role) VALUES (2,'Other fixture',%s,'staff') RETURNING id",(name+'@example.test',)).fetchone()['id']
            c.execute('INSERT INTO user_credentials(user_id,login_name,password_hash) VALUES (%s,%s,%s)',(uid,name,hasher.hash(password)))
        try:
            with patch.dict(os.environ,LOCAL_COMPANY_ID='1'),patch('sys.argv',['auth_admin','reset-password','--login-name',name]),patch('scripts.auth_admin.getpass',side_effect=[password,password]):
                with self.assertRaises(SystemExit):auth_admin.main()
            with get_db_connection() as c:self.assertTrue(hasher.verify(c.execute('SELECT password_hash FROM user_credentials WHERE user_id=%s',(uid,)).fetchone()['password_hash'],password))
        finally:
            with get_db_connection() as c:c.execute('DELETE FROM users WHERE id=%s AND company_id=2',(uid,))


class LocalConfigurationTests(unittest.TestCase):
    def test_ai_pause_reads_live_config_and_fails_closed(self):
        with patch.dict(os.environ,POSTLANE_DATA_DIR='fixture-only',AI_PROCESSING_PAUSED='false'):
            with patch('local_config.read_config',return_value={'AI_PROCESSING_PAUSED':'true'}):
                self.assertTrue(ai_processing_paused())
            with patch('local_config.read_config',return_value={'AI_PROCESSING_PAUSED':'false'}):
                self.assertFalse(ai_processing_paused())
            with patch('local_config.read_config',side_effect=OSError('unreadable')):
                self.assertTrue(ai_processing_paused())

    def test_dpapi_roundtrip(self):
        if os.name!='nt':self.skipTest('Windows only')
        encoded=crypt(b'private-test-value')
        self.assertNotIn(b'private-test-value',encoded)
        self.assertEqual(crypt(encoded,True),b'private-test-value')
    def test_insecure_lan_and_development_bypass_are_refused(self):
        with patch.dict(os.environ,AUTH_MODE='development'):
            with self.assertRaises(ValueError):validate_runtime()
    def test_port_collisions_and_out_of_range_are_refused(self):
        for app_port,n8n_port in [('5678','5678'),('5679','5678'),('8010','65535'),('0','5678')]:
            with patch.dict(os.environ,AUTH_MODE='authenticated',APP_PORT=app_port,N8N_PORT=n8n_port):
                with self.assertRaises(ValueError):validate_runtime()
        with patch.dict(os.environ,AUTH_MODE='authenticated',APP_HOST='0.0.0.0',APP_ORIGIN='http://office-server',LOCAL_COMPANY_ID='1'):
            with self.assertRaises(ValueError):validate_runtime()
    def test_html_fallback_ignores_scripts(self):
        data=message();data['payload']['parts']=[{'mimeType':'text/html','body':{'data':base64.urlsafe_b64encode(b'<p>Booking</p><script>attack()</script>').decode()}}]
        normalized=normalize_gmail(data,1)
        self.assertIn('Booking',normalized.body);self.assertNotIn('attack',normalized.body)
        self.assertIn('script',normalized.body_html)
