"""sjexport.lsf_jobs_basic: the basic bhist -l exporter."""
import unittest

from sjexport.lsf_jobs_basic import (
    FIELDNAMES,
    apply_bhist_field,
    job_output_row,
    parse_bhist_records,
)


def fields(*pairs):
    """Apply (key, value) pairs to a new record and return it."""
    record = {}
    for key, value in pairs:
        apply_bhist_field(record, key, value)
    return record


class ApplyBhistFieldTest(unittest.TestCase):
    def test_names(self):
        self.assertEqual(fields(('User', '<ivy>'), ('User Group', 'g'), ('Project Name', 'p'),
                                ('Job Name', 'j'), ('Queue', '<short>')),
                         {'user': 'ivy', 'group': 'g', 'account': 'p', 'job_name': 'j',
                          'queue': 'short'})

    def test_memory_used(self):
        self.assertEqual(fields(('MAX MEM', '44171 MB'))['mem_used'], '44171')
        self.assertEqual(fields(('Memory Utilized', '1.5 GB'))['mem_used'], '1536')
        self.assertNotIn('mem_used', fields(('MAX MEM', '-')))

    def test_processors_requested(self):
        self.assertEqual(fields(('Processors Requested', '16 Task(s)'))['cpus'], '16')
        self.assertEqual(fields(('Processors Requested', 'lots'))['cpus'], '1')

    def test_memory_request(self):
        self.assertEqual(fields(('Requested Resources', 'rusage[mem=4096]'))['mem_req'], '4096')
        self.assertNotIn('mem_req', fields(('Requested Resources', 'span[hosts=1]')))

    def test_execution_hosts(self):
        record = fields(('Execution Hosts', '<h1>*4 <h2>*4 <h1>*1'))
        # Every host as listed, and the number of different hosts
        self.assertEqual(record['nodelist'], 'h1,h2,h1')
        self.assertEqual(record['nodes'], '2')

    def test_times(self):
        record = fields(('Submit Time', 'Mon Jan  1 09:00:00 2024'),
                        ('Dispatched', 'Mon Jan  1 09:00:45 2024'),
                        ('Started', 'Mon Jan  1 09:01:00 2024'),
                        ('Finish Time', '2024/01/01 09:03:45'))
        self.assertEqual(record, {'submit_time': '2024-01-01 09:00:00',
                                  # the last start time wins
                                  'start_time': '2024-01-01 09:01:00',
                                  'end_time': '2024-01-01 09:03:45'})
        self.assertEqual(fields(('Completed', '-'), ('Started', 'Unknown')), {})

    def test_other_fields_are_ignored(self):
        self.assertEqual(fields(('Execution Home', '/home/a'), ('Submitted from host', 'login01'),
                                ('Run time', '8118 sec.')), {})


class ParseBhistRecordsTest(unittest.TestCase):
    def test_one_record_per_job(self):
        text = ('Job <1001>, Job Name <train_model>, User <alice>\n'
                'User: alice\n'
                'Queue: gpu\n'
                '                    Queue: continuation, not a field\n'
                '\n'
                'Job <1002>, Job Name <inference>, User <bob>\n'
                'User Group: chemistry\n')
        self.assertEqual(parse_bhist_records(text.splitlines(True)),
                         [{'job_id': '1001', 'user': 'alice', 'queue': 'gpu'},
                          {'job_id': '1002', 'group': 'chemistry'}])

    def test_long_keys_are_fields(self):
        key = 'k' * 45
        records = parse_bhist_records(['Job <1>\n', key + ': v\n', 'Queue: q\n'])
        self.assertEqual(records, [{'job_id': '1', 'queue': 'q'}])

    def test_empty_input(self):
        self.assertEqual(parse_bhist_records([]), [])
        self.assertEqual(parse_bhist_records(['\n']), [])


class JobOutputRowTest(unittest.TestCase):
    def test_every_column(self):
        row = job_output_row({'job_id': '1', 'cpus': '4', 'nodes': '2', 'span': 'x'})
        self.assertEqual(list(row), FIELDNAMES)
        self.assertEqual(row['cpus'], '4')
        self.assertEqual(row['nodes'], '2')
        self.assertEqual(row['mem_req'], '')

    def test_cpus_and_nodes_default_to_one(self):
        row = job_output_row({'job_id': '1'})
        self.assertEqual(row['cpus'], '1')
        self.assertEqual(row['nodes'], '1')


if __name__ == '__main__':
    unittest.main()
