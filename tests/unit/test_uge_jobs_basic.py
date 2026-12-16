"""sjexport.uge_jobs_basic: the basic qacct exporter."""
import os
import unittest

from sjexport.uge_jobs_basic import (
    FIELDNAMES,
    job_output_row,
    parse_uge_date,
    split_qacct_records,
)

FIXTURES = os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', 'fixtures', 'uge')


class SplitQacctRecordsTest(unittest.TestCase):
    def test_key_value_dict_per_record(self):
        text = ('==============================================================\n'
                'qname        gpu.q\n'
                'jobnumber    7\n'
                'qsub_time    Mon Jan  1 00:00:00 2024\n'
                'ru_wallclock 8118\n'
                '# comment\n'
                'keyonly\n'
                '\n'
                '==============================================================\n'
                '  owner      bob  \n'
                '  jobnumber  8\n')
        self.assertEqual(split_qacct_records(text.splitlines(True)), [
            {'qname': 'gpu.q', 'jobnumber': '7', 'qsub_time': 'Mon Jan  1 00:00:00 2024',
             'ru_wallclock': '8118'},
            {'owner': 'bob', 'jobnumber': '8'},
        ])

    def test_blocks_without_a_job_number_are_not_jobs(self):
        text = ('Total System Usage\n'
                '==============================================================\n'
                'qname        gpu.q\n'
                '==============================================================\n'
                'jobnumber    9\n')
        self.assertEqual(split_qacct_records(text.splitlines(True)), [{'jobnumber': '9'}])

    def test_empty_input(self):
        self.assertEqual(split_qacct_records([]), [])
        self.assertEqual(split_qacct_records(['=' * 62 + '\n', '=' * 62 + '\n']), [])

    def test_fixture(self):
        with open(os.path.join(FIXTURES, 'qacct.txt')) as f:
            records = split_qacct_records(f)
        self.assertEqual([r['jobnumber'] for r in records], ['1001', '1002', '1003'])
        self.assertEqual(records[0]['maxvmem'], '52.000G')


class ParseUgeDateTest(unittest.TestCase):
    def test_iso(self):
        self.assertEqual(parse_uge_date('Mon Jan 15 08:00:00 2024'), '2024-01-15 08:00:00')
        self.assertEqual(parse_uge_date('Mon Jan  1 00:00:00 2024'), '2024-01-01 00:00:00')

    def test_not_reported_is_blank(self):
        self.assertEqual(parse_uge_date('01/15/2024 08:01:00'), '2024-01-15 08:01:00')
        # Anything else is blank, so the column never mixes formats
        self.assertEqual(parse_uge_date('2024-01-15T08:01:00'), '')
        self.assertEqual(parse_uge_date('-/-'), '')
        self.assertEqual(parse_uge_date(''), '')
        self.assertEqual(parse_uge_date('-'), '')


class JobOutputRowTest(unittest.TestCase):
    def test_fields(self):
        rec = {'owner': 'alice', 'group': 'physics', 'project': 'proj_a',
               'department': 'defaultdepartment', 'jobnumber': '1001', 'jobname': 'train',
               'qname': 'gpu.q', 'slots': '16', 'hostname': 'node01', 'granted_pe': 'smp',
               'qsub_time': 'Mon Jan 15 08:00:00 2024', 'start_time': 'Mon Jan 15 08:05:12 2024',
               'end_time': 'Mon Jan 15 10:20:30 2024', 'exit_status': '0', 'maxvmem': '52.000G'}
        row = job_output_row(rec, 'uge', 'test-8.6')
        self.assertEqual(sorted(row), sorted(FIELDNAMES))
        self.assertEqual(row, {
            'scheduler': 'uge', 'scheduler_version': 'test-8.6',
            'user': 'alice', 'group': 'physics', 'account': 'proj_a', 'job_id': '1001',
            'job_name': 'train', 'queue': 'gpu.q', 'slots': '16', 'mem_req': '',
            'mem_used': '53248', 'nodes': '', 'nodelist': 'node01',
            'submit_time': '2024-01-15 08:00:00', 'start_time': '2024-01-15 08:05:12',
            'end_time': '2024-01-15 10:20:30', 'exit_status': '0',
        })

    def test_account_falls_back_to_department(self):
        self.assertEqual(job_output_row({'department': 'd'}, 'uge', 'x')['account'], 'd')

    def test_one_node_only_without_pe(self):
        for granted_pe, nodes in (('NONE', '1'), ('undefined', '1'), ('mpi', ''), (None, '')):
            rec = {} if granted_pe is None else {'granted_pe': granted_pe}
            self.assertEqual(job_output_row(rec, 'uge', 'x')['nodes'], nodes, granted_pe)

    def test_mem_used_from_maxvmem_then_ru_maxrss(self):
        rec = {'maxvmem': '0.000', 'ru_maxrss': '1014384'}
        self.assertEqual(job_output_row(rec, 'uge', 'x')['mem_used'], '990')
        rec = {'maxvmem': '0.000', 'ru_maxrss': '0'}
        self.assertEqual(job_output_row(rec, 'uge', 'x')['mem_used'], '')

    def test_missing_values_stay_blank(self):
        row = job_output_row({}, 'uge', 'x')
        for column in FIELDNAMES[2:]:
            self.assertEqual(row[column], '', column)


if __name__ == '__main__':
    unittest.main()
