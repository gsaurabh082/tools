import unittest
from credential_files import parse_export


class ExportTests(unittest.TestCase):
    def test_last_snapshot_only(self):
        document, entries, count = parse_export('\ufeff {"secrets":[{"user":"old","password":"old"}]}\n{"components":[{"name":"DoseWatch","secrets":[{"user":"admin","password":"new"}]}]}')
        self.assertEqual(count, 2)
        self.assertEqual([e['user'] for e in entries], ['admin'])
        self.assertEqual(entries[0]['component'], 'DoseWatch')

    def test_incomplete_export_is_rejected(self):
        for text in ['', '{} {', 'null', '{} trailing']:
            with self.subTest(text=text), self.assertRaises(ValueError):
                parse_export(text)
