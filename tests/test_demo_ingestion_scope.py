import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from scripts.demo_ingestion_scope import inbox_query


class DemoIngestionScopeTests(unittest.TestCase):
    def test_unconfigured_demo_keeps_subject_safeguard(self):
        with TemporaryDirectory() as directory:
            self.assertIn('subject:"Postlane Demo"', inbox_query(Path(directory) / 'scope.json'))

    def test_configured_scope_accepts_any_subject_but_excludes_history(self):
        with TemporaryDirectory() as directory:
            path = Path(directory) / 'scope.json'
            path.write_text(json.dumps({'after_epoch': 1790612000}), encoding='utf-8')
            self.assertEqual(inbox_query(path), 'in:inbox after:1790612000')

    def test_invalid_cutoff_fails_closed(self):
        with TemporaryDirectory() as directory:
            path = Path(directory) / 'scope.json'
            for cutoff in (None, 0, -1, True, '123 OR anything', 1.5):
                with self.subTest(cutoff=cutoff):
                    path.write_text(json.dumps({'after_epoch': cutoff}), encoding='utf-8')
                    with self.assertRaises(ValueError):
                        inbox_query(path)
