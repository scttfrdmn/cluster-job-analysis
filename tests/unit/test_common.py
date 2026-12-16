"""sjexport.common and the small config helpers."""
import contextlib
import io
import os
import tempfile
import unittest

from sjexport import common
from sjexport.bundle_lsf_config import read_table
from sjexport.lsf_config import parse_lshosts_memory


class DebugAndCoverageTest(unittest.TestCase):
    def stderr_of(self, func, *args):
        buf = io.StringIO()
        with contextlib.redirect_stderr(buf):
            func(*args)
        return buf.getvalue()

    def test_debug_record_lists_empty_fields(self):
        out = self.stderr_of(common.debug_record, 'lsf', '42', {'user': 'u', 'group': ''},
                             ['user', 'group', 'queue'])
        self.assertIn('DEBUG [lsf] job 42: 1/3 fields populated', out)
        self.assertIn('Empty: group, queue', out)

    def test_coverage_flags_empty_and_partial_columns(self):
        records = [{'user': 'u', 'queue': 'q', 'mem': ''},
                   {'user': 'u', 'queue': '', 'mem': ''},
                   {'user': 'u', 'queue': '', 'mem': ''}]
        out = self.stderr_of(common.field_coverage_summary, records,
                             ['scheduler', 'user', 'queue', 'mem'])
        self.assertIn('Field coverage (3 records)', out)
        self.assertRegex(out, r'user\s+100%\n')
        self.assertRegex(out, r'queue\s+33% ← partial')
        self.assertRegex(out, r'mem\s+0% ← empty')
        self.assertNotIn('scheduler', out)

    def test_coverage_of_nothing_prints_nothing(self):
        self.assertEqual(self.stderr_of(common.field_coverage_summary, [], ['user']), '')

    def test_streaming_coverage_matches_the_list_version(self):
        records = [{'user': 'u', 'queue': 'q'}, {'user': '', 'queue': 'q'}]
        coverage = common.FieldCoverage(['user', 'queue'])
        for record in records:
            coverage.add(record)
        self.assertEqual(coverage.records, 2)
        self.assertEqual(coverage.counts, {'user': 1, 'queue': 2})
        self.assertEqual(self.stderr_of(coverage.report),
                         self.stderr_of(common.field_coverage_summary, records, ['user', 'queue']))


class ExportStatsTest(DebugAndCoverageTest):
    def test_counts_and_date_range(self):
        stats = common.ExportStats()
        for record in ({'user': 'a', 'group': 'g', 'queue': 'q', 'submit_time': '2024-02-01 00:00:00'},
                       {'user': 'b', 'group': 'g', 'queue': '', 'submit_time': '2024-01-15T08:00:00',
                        'pe_name': 'mpi'},
                       {'user': 'a', 'group': '', 'queue': 'q', 'submit_time': ''}):
            stats.add(record)
        out = self.stderr_of(stats.report)
        self.assertIn('Jobs exported: 3\n', out)
        self.assertIn('Unique users: 2\n', out)
        self.assertIn('Unique groups: 1\n', out)
        self.assertIn('Unique queues: 1\n', out)
        self.assertIn('PE jobs: 1 (33%)\nUnique PEs: 1\n', out)
        self.assertIn('Date range: 2024-01-15 to 2024-02-01', out)

    def test_no_pe_and_no_dates(self):
        stats = common.ExportStats()
        stats.add({'user': 'a'})
        out = self.stderr_of(stats.report)
        self.assertNotIn('PE jobs', out)
        self.assertNotIn('Date range', out)


class XmlTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.path = os.path.join(self.tmp.name, 'qhost.xml')

    def tearDown(self):
        self.tmp.cleanup()

    def parse(self, text):
        with open(self.path, 'w') as fh:
            fh.write(text)
        return common.parse_xml_file(self.path)

    def test_plain_xml_parses(self):
        root = self.parse('<qhost><host name="n1"/></qhost>')
        self.assertEqual(root.find('host').get('name'), 'n1')

    def test_dtds_and_entities_are_refused(self):
        bombs = [
            '<?xml version="1.0"?><!DOCTYPE q [<!ENTITY a "aaaa">]><q>&a;</q>',
            '<!doctype q SYSTEM "file:///etc/passwd"><q/>',
            '<q><!ENTITY x "y"></q>',
        ]
        for text in bombs:
            with self.assertRaisesRegex(ValueError, 'not accepted'):
                self.parse(text)


class LsfConfigTest(unittest.TestCase):
    def test_lshosts_memory_units(self):
        self.assertEqual(parse_lshosts_memory('64G'), 65536)
        self.assertEqual(parse_lshosts_memory('1.5T'), int(1.5 * 1024 * 1024))
        self.assertEqual(parse_lshosts_memory('512M'), 512)
        self.assertEqual(parse_lshosts_memory('2048K'), 2)
        self.assertEqual(parse_lshosts_memory('4096'), 4096)
        self.assertEqual(parse_lshosts_memory(' 64g '), 65536)

    def test_read_table_by_header(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, 'bhosts.txt')
            with open(path, 'w') as fh:
                fh.write('HOST_NAME STATUS MAX\nn1 ok 32\n\nn2 closed 64 extra\n')
            self.assertEqual(read_table(path), [
                {'HOST_NAME': 'n1', 'STATUS': 'ok', 'MAX': '32'},
                {'HOST_NAME': 'n2', 'STATUS': 'closed', 'MAX': '64'},
            ])


if __name__ == '__main__':
    unittest.main()
