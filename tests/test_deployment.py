"""Recovery and packaging checks using temporary files and mocked external commands."""
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch
import zipfile
from deployment.backup import create_backup
from deployment.restore import restore_database
from deployment.package import package
from scripts.run_n8n import event_for


class DeploymentTests(unittest.TestCase):
    def test_backup_failure_is_never_marked_complete(self):
        settings={'PG_BIN':'C:/tools','DB_HOST':'127.0.0.1','DB_PORT':'5432','DB_USER':'app','DB_NAME':'app','DB_PASSWORD':'test-secret'}
        def run(command,**kwargs):
            return subprocess.CompletedProcess(command,1 if 'pg_dump.exe' in command[0] else 0,'test-user','')
        with tempfile.TemporaryDirectory() as folder,patch('deployment.backup.subprocess.run',side_effect=run):
            with self.assertRaises(RuntimeError):create_backup(settings,folder)
            self.assertEqual(list(Path(folder).rglob('COMPLETE.json')),[])
            self.assertEqual(list(Path(folder).rglob('configuration.json')),[])

    def test_restore_refuses_active_or_existing_database(self):
        settings={'DB_NAME':'postlane_restore_active','DB_HOST':'127.0.0.1','DB_PORT':'5432','DB_USER':'app'}
        with tempfile.TemporaryDirectory() as folder:
            (Path(folder)/'COMPLETE.json').touch()
            with self.assertRaises(ValueError):restore_database(settings,folder,settings['DB_NAME'],'not-a-real-password')
            with patch('deployment.restore.psycopg.connect') as connect:
                connect.return_value.__enter__.return_value.execute.return_value.fetchone.return_value=(1,)
                with self.assertRaisesRegex(ValueError,'already exists'):
                    restore_database(settings,folder,'postlane_restore_existing','not-a-real-password')
                commands=connect.return_value.__enter__.return_value.execute.call_args_list
                self.assertEqual(len(commands),1)

    def test_release_excludes_private_files_and_manifest_matches(self):
        import hashlib
        with tempfile.TemporaryDirectory() as folder:
            target=package(folder)
            with zipfile.ZipFile(target) as archive:
                names=archive.namelist()
                self.assertIn('Setup.cmd',names);self.assertIn('frontend/dist/index.html',names)
                self.assertFalse(any(x in n.split('/') for n in names for x in ('.env','.local','.git','.venv','node_modules')))
                self.assertFalse(any(n.endswith(('.dump','.dpapi','.sqlite','.log')) for n in names))
                manifest=json.loads(archive.read('MANIFEST.json'))
                for name,checksum in manifest.items():self.assertEqual(hashlib.sha256(archive.read(name)).hexdigest(),checksum)

    def test_n8n_raw_output_is_reduced_to_fixed_events(self):
        self.assertEqual(event_for('Error: secret=password customer body'),'n8n_error_inspect_local_configuration')
        self.assertIsNone(event_for('password=private OAuth token value'))

    @unittest.skipUnless(os.name=='nt','Windows job test')
    def test_windows_job_closes_owned_child(self):
        from windows_job import ProcessJob
        job=ProcessJob()
        child=subprocess.Popen([sys.executable,'-c','import time; time.sleep(120)'],creationflags=subprocess.CREATE_NO_WINDOW)
        try:
            job.add(child);job.close()
            child.wait(timeout=5)
            self.assertIsNotNone(child.returncode)
        finally:
            job.close()
            if child.poll() is None:child.kill();child.wait()
