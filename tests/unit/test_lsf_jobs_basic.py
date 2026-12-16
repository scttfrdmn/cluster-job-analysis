"""sjexport.lsf_jobs_basic: the basic bhist -l exporter."""
import os
import unittest
from datetime import datetime

from sjexport.lsf_jobs import parse_bhist_records
from sjexport.lsf_jobs_basic import FIELDNAMES, job_output_row

FIXTURES = os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', 'fixtures', 'lsf')


class JobOutputRowTest(unittest.TestCase):
    def test_fixture(self):
        with open(os.path.join(FIXTURES, 'bhist_l.txt')) as f:
            rows = [job_output_row(r) for r in parse_bhist_records(f, datetime(2024, 1, 16))]
        self.assertEqual(rows[1], {
            'user': 'bob', 'group': '', 'account': 'proj_b', 'job_id': '1002', 'job_name': 'inference',
            'queue': 'normal', 'cpus': '8', 'mem_req': '4GB', 'nodes': '2', 'nodelist': 'node102,node101',
            'submit_time': '2024-01-15 09:00:00', 'start_time': '2024-01-15 09:01:05',
            'end_time': '2024-01-15 09:06:17', 'mem_used': str(int(7.8 * 1024)),
            'exit_status': '1', 'status': 'EXIT'})

    def test_every_column_and_blanks_stay_blank(self):
        row = job_output_row({'job_id': '1', 'walltime_used': '5'})
        self.assertEqual(list(row), FIELDNAMES)
        for column in ('cpus', 'nodes', 'group', 'mem_req'):
            self.assertEqual(row[column], '', column)


if __name__ == '__main__':
    unittest.main()
