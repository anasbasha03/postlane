import os
import unittest
from unittest.mock import Mock,patch
from uuid import uuid4

from authentication import hasher
from database import get_db_connection
from scripts.auth_admin import configure_local_owner_login,LocalLoginSetupError
from test_local_product import LocalProductFixture


class OwnerLoginSetupTests(LocalProductFixture):
    def setUp(self):
        super().setUp()
        self.scope=patch.dict(os.environ,LOCAL_COMPANY_ID='1')
        self.scope.start();self.addCleanup(self.scope.stop)
        self.extra_users=[]
        with get_db_connection() as c:
            self.original=c.execute('SELECT * FROM user_credentials WHERE user_id IN (1,2)').fetchall()

    def tearDown(self):
        with get_db_connection() as c:
            for uid in self.extra_users:c.execute('DELETE FROM users WHERE id=%s',(uid,))
            c.execute('DELETE FROM auth_sessions WHERE user_id IN (1,2)')
            c.execute('DELETE FROM user_credentials WHERE user_id IN (1,2)')
            for row in self.original:
                c.execute('INSERT INTO user_credentials(user_id,login_name,password_hash,changed_at) VALUES (%s,%s,%s,%s)',
                    (row['user_id'],row['login_name'],row['password_hash'],row['changed_at']))
        super().tearDown()

    def test_owner_can_choose_new_login_without_changing_mail_or_role(self):
        name='owner-'+uuid4().hex;password='private-fixture-password-only'
        with get_db_connection() as c:
            before=c.execute('SELECT * FROM users ORDER BY id').fetchall()
            emails=c.execute('SELECT * FROM emails ORDER BY id').fetchall()
        result=configure_local_owner_login('  '+name.upper()+'  ',password,password)
        self.assertEqual(result,{'user_id':1,'company_id':1,'login_name':name})
        with get_db_connection() as c:
            row=c.execute('SELECT login_name,password_hash FROM user_credentials WHERE user_id=1').fetchone()
            self.assertEqual(row['login_name'],name)
            self.assertNotEqual(row['password_hash'],password)
            self.assertTrue(row['password_hash'].startswith('$argon2'))
            self.assertTrue(hasher.verify(row['password_hash'],password))
            self.assertEqual(c.execute('SELECT * FROM users ORDER BY id').fetchall(),before)
            self.assertEqual(c.execute('SELECT * FROM emails ORDER BY id').fetchall(),emails)
            self.assertIsNotNone(c.execute('SELECT revoked_at FROM auth_sessions WHERE user_id=1').fetchone()['revoked_at'])
        response=self.client.post('/auth/login',headers={'Origin':'https://testserver'},json={'login_name':name,'password':password})
        self.assertEqual(response.status_code,200)
        self.assertEqual(response.json()['user']['company_id'],1)
        self.assertNotIn(password,response.text)

    def test_repeat_setup_updates_existing_owner_and_revokes_sessions(self):
        first='fixture-first-password-only';second='fixture-second-password-only'
        name='owner-'+uuid4().hex
        configure_local_owner_login(name,first,first)
        configure_local_owner_login(name+'-new',second,second)
        with get_db_connection() as c:
            self.assertEqual(c.execute('SELECT count(*) AS n FROM user_credentials WHERE user_id=1').fetchone()['n'],1)
            row=c.execute('SELECT login_name,password_hash FROM user_credentials WHERE user_id=1').fetchone()
            self.assertEqual(row['login_name'],name+'-new')
            self.assertTrue(hasher.verify(row['password_hash'],second))

    def test_short_password_is_accepted_hashed_and_works_for_login(self):
        name='short-'+uuid4().hex;password='7'
        configure_local_owner_login(name,password,password)
        with get_db_connection() as c:
            stored=c.execute('SELECT password_hash FROM user_credentials WHERE user_id=1').fetchone()['password_hash']
            self.assertTrue(stored.startswith('$argon2'))
            self.assertTrue(hasher.verify(stored,password))
        response=self.client.post('/auth/login',headers={'Origin':'https://testserver'},json={'login_name':name,'password':password})
        self.assertEqual(response.status_code,200)
        self.assertEqual(set(response.json()),{'user','csrf_token'})

    def test_invalid_inputs_do_not_open_database(self):
        valid='fixture-password-for-validation'
        cases=[('',valid,valid),('contains space',valid,valid),('name\ninside',valid,valid),('x'*255,valid,valid),
               ('valid','',''),('valid','x'*1025,'x'*1025),('valid',valid,valid+'different')]
        with patch('scripts.auth_admin.get_db_connection') as connect:
            for args in cases:
                with self.subTest(kind=args[0][:12]),self.assertRaises(LocalLoginSetupError) as error:
                    configure_local_owner_login(*args)
                self.assertNotIn(valid,str(error.exception))
            connect.assert_not_called()

    def test_missing_local_scope_is_rejected(self):
        with patch.dict(os.environ,LOCAL_COMPANY_ID=''),patch('scripts.auth_admin.get_db_connection') as connect:
            with self.assertRaises(LocalLoginSetupError):configure_local_owner_login('owner','private-fixture-password','private-fixture-password')
            connect.assert_not_called()

    def test_other_workspace_login_collision_rolls_back(self):
        name='taken-'+uuid4().hex;password='private-fixture-password-only'
        with get_db_connection() as c:
            c.execute('DELETE FROM user_credentials WHERE user_id=2')
            c.execute('INSERT INTO user_credentials(user_id,login_name,password_hash) VALUES (2,%s,%s)',(name,hasher.hash(password)))
            other=c.execute('SELECT * FROM user_credentials WHERE user_id=2').fetchone()
        with self.assertRaises(LocalLoginSetupError) as error:configure_local_owner_login(name,password,password)
        self.assertNotIn(password,str(error.exception))
        with get_db_connection() as c:
            self.assertEqual(c.execute('SELECT * FROM user_credentials WHERE user_id=2').fetchone(),other)
            self.assertEqual(c.execute('SELECT * FROM user_credentials WHERE user_id=1').fetchall(),[r for r in self.original if r['user_id']==1])
            self.assertIsNone(c.execute('SELECT revoked_at FROM auth_sessions WHERE user_id=1').fetchone()['revoked_at'])

    def test_multiple_owners_are_not_guessed(self):
        with get_db_connection() as c:
            uid=c.execute("INSERT INTO users(company_id,name,email,role) VALUES (1,'Extra fixture',%s,'owner') RETURNING id",(uuid4().hex+'@example.test',)).fetchone()['id']
            self.extra_users.append(uid)
        with self.assertRaises(LocalLoginSetupError):configure_local_owner_login('owner','private-fixture-password','private-fixture-password')


@unittest.skipUnless(os.name=='nt','Native form is a Windows installation feature')
class NativeLoginFormTests(unittest.TestCase):
    def setUp(self):
        import tkinter as tk
        self.root=tk.Tk();self.root.withdraw()
        self.addCleanup(self.root.destroy)

    def test_password_entries_are_masked_and_success_clears_them(self):
        from deployment.setup_login import LoginSetupForm
        saved=Mock();complete=Mock()
        form=LoginSetupForm(self.root,complete,saver=saved)
        self.assertEqual(form.password_entry.cget('show'),'●')
        self.assertEqual(form.confirm_entry.cget('show'),'●')
        self.assertEqual(form.password.get(),'')
        form.login.set('fixture');form.password.set('private-fixture-password');form.confirmation.set('private-fixture-password')
        form.save()
        saved.assert_called_once_with('fixture','private-fixture-password','private-fixture-password')
        complete.assert_called_once();self.assertEqual(form.password.get(),'');self.assertEqual(form.confirmation.get(),'')

    def test_unexpected_error_does_not_display_secret_exception_text(self):
        from deployment.setup_login import LoginSetupForm
        secret='private-fixture-not-for-display'
        saved=Mock(side_effect=RuntimeError(secret));complete=Mock()
        form=LoginSetupForm(self.root,complete,saver=saved)
        form.password.set(secret);form.confirmation.set(secret);form.save()
        self.assertNotIn(secret,form.feedback.get());complete.assert_not_called()
        self.assertFalse(form.save_button.instate(['disabled']))
