"""Regression tests for accidental AI spending. Every provider call is mocked."""
from datetime import datetime,timedelta,timezone
import json
import os
import shutil
import subprocess
import tempfile
import unittest
from unittest.mock import patch
from fastapi import HTTPException
from database import get_db_connection
from dashboard import classify_for_company
from ingestion import ingest_email
from installation import automatic_ai_since,pause_ai_after_failure
from local_config import read_config,save_config
from mail_normalization import normalize_gmail
from scripts.product_workflows import classifier_workflow
from sync_engine import process_one,enqueue
from test_local_product import LocalProductFixture,message


class AISpendingTests(LocalProductFixture):
    def test_provider_usage_is_logged_without_changing_interpretation(self):
        result={'category_id':1,'extracted_data':{},'classification_status':'classified',
            '_provider_usage':{'model':'claude-haiku-4-5-20251001','input_tokens':3000,'output_tokens':200}}
        with patch('dashboard.call_workflow',return_value=result),self.assertLogs('postlane.classification',level='INFO') as logged:
            classify_for_company(1,1)
        record=logged.records[0]
        self.assertEqual(record.getMessage(),'ai_usage')
        self.assertEqual(record.model,'claude-haiku-4-5-20251001')
        self.assertEqual(record.input_tokens,3000);self.assertEqual(record.output_tokens,200)
        self.assertFalse(record.automatic)
        with get_db_connection() as connection:
            self.assertEqual(connection.execute('SELECT extracted_data FROM ai_interpretations WHERE email_id=1').fetchone()['extracted_data'],{})

    def test_spam_label_refresh_cannot_reset_a_paid_attempt(self):
        self.seed_job();process_one(self.provider)
        with patch('sync_engine.pause_ai_after_failure'),patch('dashboard.call_workflow',return_value={'workflow_error':'invalid_ai_json'}) as model:
            process_one(self.provider)
            with get_db_connection() as c:
                enqueue(c,1,1,'new-message','ingest',refresh=True)
            def provider(operation,**kwargs):
                return self.provider(operation,**kwargs) if operation=='profile' else message('new-message',['SPAM'])
            process_one(provider)
            with get_db_connection() as c:
                self.assertEqual(c.execute("SELECT attempts FROM processing_jobs WHERE kind='classify'").fetchone()['attempts'],1)
                # Simulate a provider label update between enqueue and processing.
                c.execute("UPDATE emails SET provider_spam=FALSE WHERE gmail_message_id='new-message'")
            self.assertFalse(process_one(self.provider))
            self.assertEqual(model.call_count,1)

    def test_first_failed_result_pauses_other_new_emails_without_extra_calls(self):
        if os.name!='nt':self.skipTest('Windows DPAPI required')
        with tempfile.TemporaryDirectory() as folder,patch.dict(os.environ,POSTLANE_DATA_DIR=folder):
            save_config(folder,{'AI_PROCESSING_PAUSED':'false'})
            self.seed_job('first-new');self.seed_job('second-new')
            process_one(self.provider);process_one(self.provider)
            with patch('dashboard.call_workflow',return_value={'workflow_error':'invalid_ai_json'}) as model:
                self.assertTrue(process_one(self.provider))
                self.assertFalse(process_one(self.provider))
                self.assertEqual(model.call_count,1)
            self.assertEqual(read_config(folder)['AI_PROCESSING_PAUSED'],'true')
            with get_db_connection() as c:
                jobs=c.execute("SELECT status,attempts FROM processing_jobs WHERE kind='classify' ORDER BY id").fetchall()
                self.assertEqual(jobs,[{'status':'failed','attempts':1},{'status':'pending','attempts':0}])

    def test_interrupted_paid_attempt_is_not_replayed(self):
        self.seed_job();process_one(self.provider)
        with get_db_connection() as c:
            c.execute("UPDATE processing_jobs SET status='running',attempts=1,locked_until=CURRENT_TIMESTAMP-INTERVAL '1 minute' WHERE kind='classify'")
        with patch('sync_engine.pause_ai_after_failure') as pause,patch('dashboard.call_workflow') as model:
            self.assertFalse(process_one(self.provider))
            pause.assert_called_once();model.assert_not_called()
        with get_db_connection() as c:
            job=c.execute("SELECT status,attempts FROM processing_jobs WHERE kind='classify'").fetchone()
            self.assertEqual(job,{'status':'failed','attempts':1})

    def test_duplicate_sync_and_read_changes_never_repeat_paid_analysis(self):
        self.seed_job();process_one(self.provider)
        result={'category_id':1,'extracted_data':{},'classification_status':'classified'}
        with patch('dashboard.call_workflow',return_value=result) as model:
            self.assertTrue(process_one(self.provider))
            for _ in range(3):
                with get_db_connection() as c:enqueue(c,1,1,'new-message','ingest',refresh=True)
                self.assertTrue(process_one(self.provider))
                self.assertFalse(process_one(self.provider))
            self.assertEqual(model.call_count,1)

    def test_stored_interpretation_survives_lost_job_completion_without_rebilling(self):
        self.seed_job();process_one(self.provider)
        with patch('dashboard.call_workflow',return_value={'category_id':1,'extracted_data':{},'classification_status':'classified'}) as model:
            process_one(self.provider)
            with get_db_connection() as c:
                c.execute("UPDATE processing_jobs SET status='pending',attempts=0 WHERE kind='classify'")
            process_one(self.provider)
            self.assertEqual(model.call_count,1)

    def test_historical_import_does_not_create_paid_job_but_offline_arrival_does(self):
        cutoff=datetime.now(timezone.utc)-timedelta(hours=1)
        def provider(operation,**kwargs):
            if operation=='profile':return self.provider(operation,**kwargs)
            item=message(kwargs['message_id'])
            when=cutoff+timedelta(minutes=1) if kwargs['message_id']=='offline-new' else cutoff-timedelta(minutes=1)
            item['internalDate']=str(int(when.timestamp()*1000))
            return item
        with patch('sync_engine.automatic_ai_since',return_value=cutoff):
            self.seed_job('old-history');process_one(provider)
            self.seed_job('offline-new');process_one(provider)
        with get_db_connection() as c:
            jobs=c.execute("SELECT provider_message_id FROM processing_jobs WHERE kind='classify'").fetchall()
            self.assertEqual(jobs,[{'provider_message_id':'offline-new'}])
            self.assertEqual(c.execute('SELECT count(*) AS n FROM emails WHERE id>2').fetchone()['n'],2)

    def test_historical_queued_job_cannot_call_model_or_be_retried(self):
        self.seed_job();process_one(self.provider)
        cutoff=datetime.now(timezone.utc)+timedelta(seconds=5)
        with patch('dashboard.automatic_ai_since',return_value=cutoff),patch('dashboard.call_workflow') as model:
            process_one(self.provider);model.assert_not_called()
        with get_db_connection() as c:
            job=c.execute("UPDATE processing_jobs SET status='failed' WHERE kind='classify' RETURNING id").fetchone()
        with patch('operations.automatic_ai_since',return_value=cutoff):
            response=self.client.post(f"/dashboard/jobs/{job['id']}/retry",headers=self.headers)
            self.assertEqual(response.status_code,409)

    def test_paid_payload_excludes_html_headers_and_duplicate_body(self):
        payload=normalize_gmail(message('large-html'),1)
        payload.body_html='<html>'+('large-markup'*20000)+'</html>'
        payload.source_metadata={'headers':[{'name':'private-raw-header','value':'x'*50000}]}
        payload.body='R'*50000
        with get_db_connection() as c:eid=ingest_email(c,1,payload).email_id
        with patch('dashboard.call_workflow',return_value={'category_id':1,'extracted_data':{},'classification_status':'classified'}) as model:
            classify_for_company(eid,1)
            sent=model.call_args.args[1]
            self.assertEqual(len(sent['email']['body']),8000)
            self.assertNotIn('body_html',sent['email']);self.assertNotIn('source_metadata',sent['email'])
            self.assertEqual(sent['conversation'],[])
            self.assertLessEqual(len(json.dumps(sent,default=str).encode()),32000)
        with get_db_connection() as c:
            row=c.execute('SELECT length(body) AS body,length(body_html) AS html FROM emails WHERE id=%s',(eid,)).fetchone()
            self.assertEqual(row['body'],50000);self.assertGreater(row['html'],200000)

    def test_concurrent_analysis_for_same_email_does_not_make_second_call(self):
        def model(*args):
            with self.assertRaises(HTTPException) as error:classify_for_company(1,1)
            self.assertEqual(error.exception.status_code,409)
            return {'category_id':1,'extracted_data':{},'classification_status':'classified'}
        with patch('dashboard.call_workflow',side_effect=model) as call:
            classify_for_company(1,1)
            self.assertEqual(call.call_count,1)


class AIContractTests(unittest.TestCase):
    def test_n8n_result_parser_without_network_or_model_calls(self):
        node=shutil.which('node')
        if not node:self.skipTest('Node is needed for the offline workflow contract test')
        workflow=classifier_workflow({}, {})
        claude=next(n for n in workflow['nodes'] if n['name']=='Claude')
        self.assertFalse(claude['retryOnFail']);self.assertFalse(claude['parameters']['simplify'])
        self.assertEqual(claude['parameters']['modelId']['value'],'claude-haiku-4-5-20251001')
        self.assertEqual(claude['parameters']['options']['maxTokens'],1000)
        code=next(n['parameters']['jsCode'] for n in workflow['nodes'] if n['name']=='JSON result')
        valid={'category_id':1,'extracted_data':{},'classification_status':'classified'}
        fixtures=[({'content':[{'type':'text','text':json.dumps(valid)}]},valid),
            ({'model':'claude-haiku-4-5-20251001','usage':{'input_tokens':1234,'output_tokens':120},
                'content':[{'type':'text','text':json.dumps(valid)}]},
                {**valid,'_provider_usage':{'model':'claude-haiku-4-5-20251001','input_tokens':1234,'output_tokens':120}}),
            ({'content':[{'type':'text','text':'```json\n'+json.dumps(valid)+'\n```'}]},valid),
            ({'stop_reason':'max_tokens','content':[{'type':'text','text':'{"category_id":'}]},{'workflow_error':'ai_output_truncated'}),
            ({'content':[{'type':'text','text':'[]'}]},{'workflow_error':'invalid_ai_json'}),
            ({'error':'credit balance is too low'},{'workflow_error':'anthropic_credit'}),
            ({'error':'private upstream data'},{'workflow_error':'anthropic_unavailable'})]
        runner="const fs=require('node:fs'),vm=require('node:vm');const x=JSON.parse(fs.readFileSync(0,'utf8'));const fn=vm.runInNewContext('(function($json){'+x.code+'})',{});process.stdout.write(JSON.stringify(x.fixtures.map(f=>fn(f)[0].json)));"
        result=subprocess.run([node,'-e',runner],input=json.dumps({'code':code,'fixtures':[f[0] for f in fixtures]}),capture_output=True,text=True,check=True,timeout=10)
        self.assertEqual(json.loads(result.stdout),[f[1] for f in fixtures])

    def test_failure_pause_is_durable_and_keeps_fixed_arrival_cutoff(self):
        if os.name!='nt':self.skipTest('Windows DPAPI required')
        cutoff='2026-10-04T12:00:00+00:00'
        with tempfile.TemporaryDirectory() as folder,patch.dict(os.environ,POSTLANE_DATA_DIR=folder):
            save_config(folder,{'AI_AUTOMATIC_SINCE':cutoff,'AI_PROCESSING_PAUSED':'false','DB_NAME':'fixture'})
            pause_ai_after_failure()
            self.assertEqual(read_config(folder)['AI_PROCESSING_PAUSED'],'true')
            self.assertEqual(read_config(folder)['DB_NAME'],'fixture')
            self.assertEqual(automatic_ai_since().isoformat(),cutoff)
