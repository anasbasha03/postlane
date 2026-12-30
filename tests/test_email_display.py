"""Inbox-period, read-state, image and reset regressions in disposable PostgreSQL."""
import base64
import json
import shutil
import subprocess
import unittest
from datetime import datetime, timezone
from unittest.mock import patch
from uuid import uuid4

from psycopg.types.json import Jsonb

from dashboard import period_bounds
from database import get_db_connection
from gmail_provider import ProviderError
from ingestion import ingest_email
from mail_normalization import normalize_gmail, readable_text
from scripts.clear_demo_messages import clear_company_messages
from scripts.product_workflows import gmail_bridge
from tests.test_local_product import LocalProductFixture, message


class EmailDisplayTests(LocalProductFixture):
    def setUp(self):
        super().setUp()
        self.sender=patch.dict('os.environ',CONNECTED_GMAIL_ACCOUNT_ID='1')
        self.sender.start();self.addCleanup(self.sender.stop)
        with get_db_connection() as connection:
            self.original=connection.execute('SELECT is_unread,provider_labels,source_metadata,received_at FROM emails WHERE id=1').fetchone()
            connection.execute("UPDATE emails SET is_unread=TRUE,provider_labels=ARRAY['INBOX','UNREAD'] WHERE id=1")

    def tearDown(self):
        with get_db_connection() as connection:
            connection.execute('UPDATE emails SET is_unread=%s,provider_labels=%s,source_metadata=%s,received_at=%s WHERE id=1',
                (self.original['is_unread'],self.original['provider_labels'],Jsonb(self.original['source_metadata']),self.original['received_at']))
        super().tearDown()

    def provider(self,operation,**arguments):
        if operation=='profile':return {'emailAddress':'A@example.test'}
        if operation=='mark_read':return {'id':'message-A','labelIds':['INBOX']}
        if operation=='attachment':return {'data':base64.urlsafe_b64encode(b'\x89PNG\r\n\x1a\nsynthetic-image').decode()}
        return super().provider(operation,**arguments)

    def test_calendar_boundaries_in_india(self):
        # 1 October India time, although UTC is still 30 September.
        now=datetime(2026,9,30,19,0,tzinfo=timezone.utc)
        start,end=period_bounds('today',330,now)
        self.assertEqual(start.isoformat(),'2026-09-30T18:30:00+00:00')
        self.assertEqual(end.isoformat(),'2026-10-01T18:30:00+00:00')
        self.assertEqual(period_bounds('week',330,now)[0].isoformat(),'2026-09-27T18:30:00+00:00')
        self.assertEqual(period_bounds('month',330,now)[1].isoformat(),'2026-10-31T18:30:00+00:00')
        self.assertIsNone(period_bounds('lifetime',330,now))

    def test_period_counts_list_categories_and_tenant_agree(self):
        frozen=datetime(2026,10,4,14,0,tzinfo=timezone.utc)
        original=period_bounds
        with get_db_connection() as connection:
            connection.execute('UPDATE emails SET received_at=%s WHERE id=1',(frozen,))
        for stamp in ('2026-10-03T10:00:00+00:00','2026-09-29T10:00:00+00:00','2026-09-05T10:00:00+00:00'):
            data=message('date-'+uuid4().hex)
            data['internalDate']=str(int(datetime.fromisoformat(stamp).timestamp()*1000))
            with get_db_connection() as connection:
                row=ingest_email(connection,1,normalize_gmail(data,1))
                connection.execute('UPDATE emails SET category_id=1 WHERE id=%s',(row.email_id,))
        with patch('dashboard.period_bounds',side_effect=lambda period,offset,now=None:original(period,offset,frozen)):
            for period,total in [('today',1),('week',3),('month',2),('lifetime',4)]:
                result=self.client.get('/dashboard/workspace',params={'period':period,'utc_offset_minutes':330}).json()
                self.assertEqual(result['overview']['counts']['total'],total)
                self.assertEqual(result['mail']['total'],total)
                self.assertEqual(result['overview']['categories'][0]['count'],total)
                self.assertNotIn(2,[row['id'] for row in result['mail']['items']])
            self.assertEqual(self.client.get('/dashboard/workspace').json()['mail']['total'],1)
        for params in ({'period':'bad'},{'utc_offset_minutes':9999}):
            self.assertEqual(self.client.get('/dashboard/workspace',params=params).status_code,422)

    def test_opening_read_action_updates_gmail_and_is_idempotent(self):
        with patch('email_display.gmail',side_effect=self.provider) as provider,patch('dashboard.call_workflow') as ai:
            response=self.client.post('/dashboard/emails/1/read',headers=self.headers)
            self.assertEqual(response.status_code,200)
            self.assertFalse(response.json()['is_unread'])
            self.assertFalse(self.client.get('/dashboard/emails/1').json()['email']['is_unread'])
            self.assertEqual(self.client.post('/dashboard/emails/1/read',headers=self.headers).status_code,200)
            self.assertEqual(provider.call_count,2) # Profile and modify only once.
            provider.assert_any_call('mark_read',message_id='message-A')
            ai.assert_not_called()
        with get_db_connection() as connection:
            self.assertNotIn('UNREAD',connection.execute('SELECT provider_labels FROM emails WHERE id=1').fetchone()['provider_labels'])

    def test_read_requires_csrf_and_tenant_membership(self):
        with patch('email_display.gmail') as provider:
            self.assertEqual(self.client.post('/dashboard/emails/1/read').status_code,403)
            for email_id in (2,999999):
                self.assertEqual(self.client.post(f'/dashboard/emails/{email_id}/read',headers=self.headers).status_code,404)
            provider.assert_not_called()

    def test_read_provider_failure_keeps_unread_and_hides_details(self):
        with patch('email_display.gmail',side_effect=ProviderError(401,'private OAuth credential details')):
            response=self.client.post('/dashboard/emails/1/read',headers=self.headers)
            self.assertEqual(response.status_code,503)
            self.assertNotIn('private',response.text)
        self.assertTrue(self.client.get('/dashboard/emails/1').json()['email']['is_unread'])

    def test_read_wrong_connected_account_cannot_use_gmail(self):
        with patch.dict('os.environ',CONNECTED_GMAIL_ACCOUNT_ID='2'),patch('email_display.gmail') as provider:
            self.assertEqual(self.client.post('/dashboard/emails/1/read',headers=self.headers).status_code,409)
            provider.assert_not_called()

    def test_read_wrong_provider_identity_is_refused(self):
        with patch('email_display.gmail',return_value={'emailAddress':'other@example.test'}) as provider:
            self.assertEqual(self.client.post('/dashboard/emails/1/read',headers=self.headers).status_code,503)
            self.assertEqual(provider.call_count,1)

    def set_image(self,mime='image/png',size=24):
        with get_db_connection() as connection:
            connection.execute('UPDATE emails SET source_metadata=%s WHERE id=1',(Jsonb({'inline_images':[
                {'content_id':'photo@example.test','part_id':'1.2','mime_type':mime,'size':size,'attachment_id':'photo-id'}]}),))

    def test_inline_image_is_authenticated_tenant_scoped_raster(self):
        self.set_image()
        with patch('email_display.gmail',side_effect=self.provider) as provider:
            response=self.client.get('/dashboard/emails/1/image',params={'cid':'photo@example.test'})
            self.assertEqual(response.status_code,200)
            self.assertEqual(response.headers['content-type'],'image/png')
            self.assertEqual(response.headers['cache-control'],'no-store')
            self.assertTrue(response.content.startswith(b'\x89PNG'))
            provider.assert_any_call('attachment',message_id='message-A',attachment_id='photo-id')
        with patch('email_display.gmail') as provider:
            self.assertEqual(self.client.get('/dashboard/emails/2/image',params={'cid':'photo@example.test'}).status_code,404)
            self.client.cookies.clear()
            self.assertEqual(self.client.get('/dashboard/emails/1/image',params={'cid':'photo@example.test'}).status_code,401)
            provider.assert_not_called()

    def test_unsafe_or_oversized_inline_images_are_refused(self):
        for mime,size,code in [('image/svg+xml',100,404),('image/png',3_000_001,413)]:
            self.set_image(mime,size)
            with patch('email_display.gmail',side_effect=self.provider) as provider:
                self.assertEqual(self.client.get('/dashboard/emails/1/image',params={'cid':'photo@example.test'}).status_code,code)
                self.assertEqual(provider.call_count,1) # No attachment download.
        self.set_image()
        with patch('email_display.gmail',side_effect=lambda operation,**args:{'emailAddress':'A@example.test'} if operation=='profile' else {'data':'invalid%base64'}):
            self.assertEqual(self.client.get('/dashboard/emails/1/image',params={'cid':'photo@example.test'}).status_code,502)

    def test_normalization_retains_cid_references_without_binary_storage(self):
        data=message()
        data['payload']['parts'].append({'mimeType':'image/png','partId':'2','filename':'photo.png',
            'headers':[{'name':'Content-ID','value':'<photo@example.test>'}],
            'body':{'attachmentId':'photo-id','size':20}})
        normalized=normalize_gmail(data,1)
        self.assertEqual(normalized.source_metadata['inline_images'][0]['content_id'],'photo@example.test')
        self.assertNotIn('data',normalized.source_metadata['inline_images'][0])
        self.assertEqual(readable_text('<p>Hello</p><script>secret()</script><a href="https://example.test">Booking</a>'),
            'Hello\nBooking https://example.test')
        self.assertEqual(readable_text('Hello\n\n\n\nWorld'),'Hello\n\nWorld')

    def test_clear_only_company_inbox_rolls_back_in_fixture(self):
        with get_db_connection() as connection:
            connection.execute('SAVEPOINT inbox_reset')
            try:
                removed=clear_company_messages(connection,1,datetime.now(timezone.utc))
                self.assertEqual(removed,1)
                self.assertEqual(connection.execute('SELECT count(*) AS n FROM emails WHERE company_id=1').fetchone()['n'],0)
                self.assertEqual(connection.execute('SELECT count(*) AS n FROM emails WHERE company_id=2').fetchone()['n'],1)
                self.assertEqual(connection.execute('SELECT count(*) AS n FROM categories WHERE company_id=1').fetchone()['n'],1)
                self.assertIsNone(connection.execute('SELECT history_id FROM mailbox_sync WHERE email_account_id=1').fetchone()['history_id'])
            finally:connection.execute('ROLLBACK TO SAVEPOINT inbox_reset')


class GmailDisplayContractTests(unittest.TestCase):
    def test_generated_bridge_only_allows_scoped_read_and_attachment_requests(self):
        node=shutil.which('node')
        if not node:self.skipTest('Node required for offline bridge verification')
        workflow=gmail_bridge({}, {})
        request_node=next(n for n in workflow['nodes'] if n['name']=='Gmail request')
        http=next(n for n in workflow['nodes'] if n['name']=='Gmail API')
        self.assertEqual(http['parameters']['method'],'GET')
        self.assertIs(http['parameters']['sendBody'],False)
        mark=next(n for n in workflow['nodes'] if n['name']=='Gmail mark read')
        self.assertEqual(mark['parameters']['method'],'POST')
        self.assertIs(mark['parameters']['sendBody'],True)
        self.assertEqual(mark['parameters']['contentType'],'json')
        self.assertEqual(json.loads(mark['parameters']['jsonBody']),{'removeLabelIds':['UNREAD']})
        self.assertEqual(workflow['connections']['Read update?']['main'][0][0]['node'],'Gmail mark read')
        self.assertEqual(workflow['connections']['Read update?']['main'][1][0]['node'],'Gmail API')
        fixtures=[{'operation':'get','message_id':'message1'},
            {'operation':'mark_read','message_id':'message1','removeLabelIds':['INBOX']},
            {'operation':'attachment','message_id':'message1','attachment_id':'image-id'},
            {'operation':'attachment','message_id':'../other','attachment_id':'image-id'},
            {'operation':'delete','message_id':'message1'}]
        runner="const fs=require('node:fs'),vm=require('node:vm');const x=JSON.parse(fs.readFileSync(0,'utf8'));const fn=vm.runInNewContext('(function($json){'+x.code+'})',{});process.stdout.write(JSON.stringify(x.fixtures.map(body=>{try{return fn({body})[0].json}catch{return {rejected:true}}})));"
        result=subprocess.run([node,'-e',runner],input=json.dumps({'code':request_node['parameters']['jsCode'],'fixtures':fixtures}),
            capture_output=True,text=True,check=True,timeout=10)
        outputs=json.loads(result.stdout)
        self.assertEqual(outputs[0]['method'],'GET')
        self.assertEqual(outputs[1]['method'],'POST')
        self.assertEqual(outputs[1]['body'],{'removeLabelIds':['UNREAD']})
        self.assertEqual(outputs[2]['url'],'https://gmail.googleapis.com/gmail/v1/users/me/messages/message1/attachments/image-id')
        self.assertEqual(outputs[3:], [{'rejected':True},{'rejected':True}])
