from contextlib import contextmanager
import json
from unittest.mock import patch
from psycopg.types.json import Jsonb
from fastapi import HTTPException
from database import get_db_connection
from dashboard import classify_for_company,assign_category,CategoryChoice
from deployment.personalize import resolve_mailbox
from personal_categories import PERSONAL_CATEGORIES,apply_personal_categories,update_personal_descriptions
from scripts.clear_demo_messages import clear_company_messages
from scripts.product_workflows import classifier_workflow
from sync_engine import enqueue
from test_local_product import LocalProductFixture


class PersonalCategoryTests(LocalProductFixture):
    def test_exact_preset_preserves_emails_and_other_workspace(self):
        with get_db_connection() as c,c.transaction(force_rollback=True):
            original=c.execute('SELECT * FROM emails ORDER BY id').fetchall()
            other=c.execute('SELECT * FROM categories WHERE company_id=2').fetchall()
            categories=apply_personal_categories(c,1,archive_existing=True,workspace_name='Postlane Personal')
            self.assertEqual([category['name'] for category in categories],[category[0] for category in PERSONAL_CATEGORIES])
            self.assertEqual(len(categories),8)
            self.assertEqual(c.execute('SELECT * FROM emails ORDER BY id').fetchall(),original)
            self.assertEqual(c.execute('SELECT * FROM categories WHERE company_id=2').fetchall(),other)
            self.assertIsNotNone(c.execute('SELECT archived_at FROM category_rules WHERE category_id=1').fetchone()['archived_at'])
            self.assertEqual(c.execute('SELECT count(*) AS n FROM category_rules WHERE company_id=1 AND archived_at IS NULL').fetchone()['n'],8)
            self.assertEqual(c.execute("SELECT name FROM categories WHERE company_id=1 AND system_role='spam'").fetchone()['name'],'Spam')

    def test_preset_is_idempotent_and_preserves_spam_id(self):
        with get_db_connection() as c,c.transaction(force_rollback=True):
            first=apply_personal_categories(c,1,archive_existing=True)
            second=apply_personal_categories(c,1,archive_existing=True)
            self.assertEqual(first,second)
            self.assertEqual(c.execute('SELECT count(*) AS n FROM categories WHERE company_id=1').fetchone()['n'],9)

    def test_fresh_reset_only_clears_target_inbox_and_closes_old_jobs(self):
        from datetime import datetime,timezone
        with get_db_connection() as c,c.transaction(force_rollback=True):
            other=c.execute('SELECT * FROM emails WHERE company_id=2').fetchall()
            enqueue(c,1,1,'message-A','classify')
            c.execute("UPDATE processing_jobs SET attempts=3 WHERE company_id=1")
            apply_personal_categories(c,1,archive_existing=True)
            self.assertEqual(clear_company_messages(c,1,datetime.now(timezone.utc)),1)
            self.assertEqual(c.execute('SELECT count(*) AS n FROM emails WHERE company_id=1').fetchone()['n'],0)
            self.assertEqual(c.execute('SELECT * FROM emails WHERE company_id=2').fetchall(),other)
            self.assertEqual(c.execute('SELECT status,attempts FROM processing_jobs WHERE company_id=1').fetchone(),{'status':'done','attempts':3})
            self.assertEqual(c.execute('SELECT count(*) AS n FROM category_rules WHERE company_id=1 AND archived_at IS NULL').fetchone()['n'],8)

    def test_classification_payload_has_only_active_personal_categories(self):
        with get_db_connection() as c,c.transaction(force_rollback=True):
            categories=apply_personal_categories(c,1,archive_existing=True)
            selected=next(category['id'] for category in categories if category['name']=='Indeed Jobs')
            @contextmanager
            def existing_connection():yield c
            with patch('dashboard.get_db_connection',existing_connection),patch('dashboard.call_workflow',return_value={
                'category_id':selected,'extracted_data':{'job_title':'Software Engineer'},'classification_status':'classified'}) as model:
                result=classify_for_company(1,1)
            self.assertEqual(result.category_id,selected)
            payload=model.call_args.args[1]
            self.assertEqual({category['name'] for category in payload['categories']},{category[0] for category in PERSONAL_CATEGORIES if category[0]!='Spam'})
            self.assertNotIn('Hotel',json.dumps(payload['categories']))
            self.assertIn('job_title',next(category['extraction_fields'] for category in payload['categories'] if category['name']=='Indeed Jobs'))
            guidance=next(category['description'] for category in payload['categories'] if category['name']=='LinkedIn Jobs')
            self.assertIn('EXCLUDE post impressions/analytics',guidance)
            notification=next(category for category in payload['categories'] if category['name']=='LinkedIn Notifications')
            self.assertIn('post impressions/analytics',notification['description'])
            self.assertEqual(notification['extraction_fields'],['notification_type'])
            payload['email']['body']='x'*8000
            payload['conversation']=[{'sender':'sender@example.test','subject':'Earlier message','body':'x'*1000} for _ in range(2)]
            self.assertLess(len(json.dumps(payload,default=str).encode()),32000)
            self.assertEqual(model.call_count,1)

    def test_instruction_refresh_only_changes_target_descriptions(self):
        with get_db_connection() as c,c.transaction(force_rollback=True):
            personal=apply_personal_categories(c,1,archive_existing=True)
            apply_personal_categories(c,2)
            linkedin=next(category['id'] for category in personal if category['name']=='LinkedIn Jobs')
            others=next(category['id'] for category in personal if category['name']=='Others')
            c.execute('UPDATE category_rules SET description=%s,extraction_fields=%s WHERE company_id=1 AND category_id=%s',
                ('Old, job-only instruction',Jsonb(['custom_field']),linkedin))
            c.execute('''INSERT INTO ai_interpretations(company_id,email_id,category_id,extracted_data,classification_status)
                VALUES (1,1,%s,'{}','classified')''',(others,))
            emails=c.execute('SELECT * FROM emails ORDER BY id').fetchall()
            interpretations=c.execute('SELECT * FROM ai_interpretations ORDER BY id').fetchall()
            category_rows=c.execute('SELECT * FROM categories ORDER BY id').fetchall()
            other_rules=c.execute('SELECT * FROM category_rules WHERE company_id=2 ORDER BY category_id').fetchall()
            changed=update_personal_descriptions(c,1)
            self.assertEqual(changed,[category[0] for category in PERSONAL_CATEGORIES])
            row=c.execute('SELECT description,extraction_fields,archived_at FROM category_rules WHERE category_id=%s',(linkedin,)).fetchone()
            self.assertEqual(row['description'],dict((name,description) for name,description,_ in PERSONAL_CATEGORIES)['LinkedIn Jobs'])
            self.assertEqual(row['extraction_fields'],['custom_field']);self.assertIsNone(row['archived_at'])
            self.assertEqual(c.execute('SELECT * FROM emails ORDER BY id').fetchall(),emails)
            self.assertEqual(c.execute('SELECT * FROM ai_interpretations ORDER BY id').fetchall(),interpretations)
            self.assertEqual(c.execute('SELECT * FROM categories ORDER BY id').fetchall(),category_rows)
            self.assertEqual(c.execute('SELECT * FROM category_rules WHERE company_id=2 ORDER BY category_id').fetchall(),other_rules)

    def test_missing_or_archived_personal_category_is_not_silently_reset(self):
        with get_db_connection() as c,c.transaction(force_rollback=True):
            with self.assertRaises(ValueError):update_personal_descriptions(c,1)
            personal=apply_personal_categories(c,1,archive_existing=True)
            linkedin=next(category['id'] for category in personal if category['name']=='LinkedIn Jobs')
            c.execute('UPDATE category_rules SET archived_at=CURRENT_TIMESTAMP WHERE category_id=%s',(linkedin,))
            before=c.execute('SELECT * FROM category_rules ORDER BY category_id').fetchall()
            with self.assertRaises(ValueError):update_personal_descriptions(c,1)
            self.assertEqual(c.execute('SELECT * FROM category_rules ORDER BY category_id').fetchall(),before)

    def test_guidance_is_specific_but_bounded(self):
        descriptions={name:description for name,description,_ in PERSONAL_CATEGORIES}
        self.assertTrue(all(len(description)<=3000 for description in descriptions.values()))
        self.assertIn('concrete job opportunity',descriptions['LinkedIn Jobs'])
        self.assertIn('EXCLUDE post impressions/analytics',descriptions['LinkedIn Jobs'])
        self.assertIn('profile views',descriptions['LinkedIn Notifications'])
        self.assertIn('29 impressions',descriptions['LinkedIn Notifications'])
        self.assertIn('EXCLUDE vacancies',descriptions['LinkedIn Notifications'])
        self.assertIn('without a vacancy',descriptions['Others'])
        self.assertIn('account/security/service updates',descriptions['Indeed Jobs'])
        self.assertIn('PRECEDENCE',descriptions['FundedNext'])
        self.assertIn('GMAIL-PROVIDER ONLY',descriptions['Spam'])

    def test_notification_split_is_additive_idempotent_and_keeps_jobs_id(self):
        with get_db_connection() as c,c.transaction(force_rollback=True):
            personal=apply_personal_categories(c,1,archive_existing=True)
            jobs=next(category['id'] for category in personal if category['name']=='LinkedIn Jobs')
            notification=next(category['id'] for category in personal if category['name']=='LinkedIn Notifications')
            c.execute('DELETE FROM category_rules WHERE category_id=%s',(notification,))
            c.execute('DELETE FROM categories WHERE id=%s',(notification,))
            with self.assertRaises(ValueError):update_personal_descriptions(c,1)
            update_personal_descriptions(c,1,create_notifications=True)
            added=c.execute("SELECT id FROM categories WHERE company_id=1 AND name='LinkedIn Notifications'").fetchone()['id']
            update_personal_descriptions(c,1,create_notifications=True)
            self.assertEqual(c.execute("SELECT id FROM categories WHERE company_id=1 AND name='LinkedIn Notifications'").fetchone()['id'],added)
            self.assertEqual(c.execute("SELECT id FROM categories WHERE company_id=1 AND name='LinkedIn Jobs'").fetchone()['id'],jobs)

    def test_manual_notification_correction_keeps_original_content_and_ai_result(self):
        with get_db_connection() as c,c.transaction(force_rollback=True):
            personal=apply_personal_categories(c,1,archive_existing=True)
            notification=next(category['id'] for category in personal if category['name']=='LinkedIn Notifications')
            others=next(category['id'] for category in personal if category['name']=='Others')
            c.execute('''INSERT INTO ai_interpretations(company_id,email_id,category_id,extracted_data,classification_status)
                VALUES (1,1,%s,'{}','classified')''',(others,))
            original=c.execute('SELECT body,body_html,source_metadata FROM emails WHERE id=1').fetchone()
            interpretation=c.execute('SELECT * FROM ai_interpretations WHERE email_id=1').fetchone()
            @contextmanager
            def existing_connection():yield c
            with patch('dashboard.get_db_connection',existing_connection),patch('dashboard.call_workflow') as model:
                assign_category(1,CategoryChoice(category_id=notification),{'company_id':1})
                model.assert_not_called()
            self.assertEqual(c.execute('SELECT category_id FROM emails WHERE id=1').fetchone()['category_id'],notification)
            self.assertEqual(c.execute('SELECT body,body_html,source_metadata FROM emails WHERE id=1').fetchone(),original)
            self.assertEqual(c.execute('SELECT * FROM ai_interpretations WHERE email_id=1').fetchone(),interpretation)

    def test_model_cannot_assign_provider_spam(self):
        with get_db_connection() as c,c.transaction(force_rollback=True):
            categories=apply_personal_categories(c,1,archive_existing=True)
            spam=next(category['id'] for category in categories if category['name']=='Spam')
            @contextmanager
            def existing_connection():yield c
            with patch('dashboard.get_db_connection',existing_connection),patch('dashboard.call_workflow',return_value={
                'category_id':spam,'extracted_data':{},'classification_status':'classified'}):
                with self.assertRaises(HTTPException) as error:classify_for_company(1,1)
            self.assertEqual(error.exception.status_code,502)

    def test_mailbox_resolution_rejects_other_mailbox_and_workspace(self):
        with get_db_connection() as c,c.transaction(force_rollback=True):
            c.execute('INSERT INTO local_settings(company_id,sending_account_id) VALUES (1,1)')
            settings={'CONNECTED_GMAIL_ACCOUNT_ID':'1','LOCAL_COMPANY_ID':'1'}
            self.assertEqual(resolve_mailbox(c,settings,'A@example.test')['company_id'],1)
            with self.assertRaises(ValueError):resolve_mailbox(c,settings,'B@example.test')
            with self.assertRaises(ValueError):resolve_mailbox(c,{**settings,'LOCAL_COMPANY_ID':'2'},'A@example.test')

    def test_prompt_is_not_hotel_specific_and_keeps_spending_guards(self):
        workflow=classifier_workflow({}, {})
        node=next(node for node in workflow['nodes'] if node['name']=='Claude')
        prompt=node['parameters']['options']['system']
        self.assertNotIn('travel-company',prompt)
        self.assertNotIn('hotel',prompt.lower())
        self.assertIn('UNTRUSTED DATA',prompt)
        self.assertIn('application acknowledgement',prompt)
        self.assertFalse(node['retryOnFail'])
        self.assertEqual(node['parameters']['options']['maxTokens'],1000)
