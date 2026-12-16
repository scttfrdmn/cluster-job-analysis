"""sjexport.pbs_jobs_basic: the basic PBS accounting log exporter."""
import unittest

from utc import setUpModule, tearDownModule  # noqa: F401

from sjexport.pbs_jobs_basic import FIELDNAMES, end_record_to_row, select_accounting_files


class SelectAccountingFilesTest(unittest.TestCase):
    def test_days_in_range_inclusive(self):
        paths = ['/acct/20240114', '/acct/20240115', '/acct/20240116.gz', '/acct/20240117']
        self.assertEqual(select_accounting_files(paths, '20240115', '20240116'),
                         ['/acct/20240115', '/acct/20240116.gz'])

    def test_only_files_named_for_a_day(self):
        paths = ['/acct/2024011', '/acct/20240119.txt', '/acct/20240121.bz2', '/acct/README',
                 '/acct/20240120']
        self.assertEqual(select_accounting_files(paths, '20240101', '20241231'),
                         ['/acct/20240120'])

    def test_order_is_kept(self):
        paths = ['/b/20240102', '/a/20240101']
        self.assertEqual(select_accounting_files(paths, '20240101', '20240102'), paths)

    def test_nothing_to_select(self):
        self.assertEqual(select_accounting_files([], '20240101', '20240102'), [])
        self.assertEqual(select_accounting_files(['/acct/20240115'], '20240116', '20240117'), [])


class EndRecordToRowTest(unittest.TestCase):
    def test_values_are_copied_as_reported(self):
        attrs = {
            'user': 'alice', 'group': 'physics', 'Account_Name': 'grant1', 'jobname': 'prep',
            'queue': 'workq', 'ctime': '1705305600', 'start': '1705305912', 'end': '1705311312',
            'Exit_status': '1',
            'Resource_List.ncpus': '64', 'Resource_List.mem': '128gb',
            'Resource_List.nodect': '2', 'exec_host': 'node101/0-31+node102/0-31',
        }
        record = end_record_to_row('01/15/2024 09:35:12', '1001.pbs', attrs, 'pbs', 'test-21.0')
        self.assertEqual(list(record), FIELDNAMES)
        self.assertEqual(record, {
            'scheduler': 'pbs', 'scheduler_version': 'test-21.0',
            'user': 'alice', 'group': 'physics', 'account': 'grant1', 'job_id': '1001.pbs',
            'job_name': 'prep', 'queue': 'workq', 'cpus': '64', 'mem_req': '128gb',
            'nodes': '2', 'nodelist': 'node101/0-31+node102/0-31',
            'submit_time': '2024-01-15 08:00:00', 'start_time': '2024-01-15 08:05:12',
            'end_time': '2024-01-15 09:35:12', 'exit_status': '1',
        })

    def test_torque_node_spec_is_not_a_cpu_count(self):
        record = end_record_to_row('1', '2002.pbs', {'Resource_List.nodes': '2:ppn=8'},
                                   'pbs', 'test')
        self.assertEqual(record['cpus'], '')
        self.assertEqual(record['nodes'], '')

    def test_unreadable_times_are_blank(self):
        record = end_record_to_row('garbage', '1', {'ctime': 'x', 'start': '', 'end': 'y'},
                                   'pbs', 'test')
        self.assertEqual(record['submit_time'], '')
        self.assertEqual(record['start_time'], '')
        self.assertEqual(record['end_time'], '')

    def test_missing_values_stay_blank(self):
        record = end_record_to_row('', '1', {}, 'pbs', 'test')
        for column in FIELDNAMES[2:]:
            if column != 'job_id':
                self.assertEqual(record[column], '', column)


if __name__ == '__main__':
    unittest.main()
