"""sjexport.lsf_jobs: bhist -l parsing."""
import os
import unittest

from sjexport.lsf_jobs import (
    FIELDNAMES,
    apply_bhist_field,
    job_output_row,
    lsf_elapsed_seconds,
    lsf_mem_mb,
    parse_bhist_records,
    parse_job_header,
    parse_lsf_date,
    split_bhist_field,
)

FIXTURES = os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', 'fixtures', 'lsf')


def fields(*lines):
    """Apply 'Key: value' lines to a new record and return it."""
    record = {}
    for line in lines:
        apply_bhist_field(record, *split_bhist_field(line))
    return record


class ParseLsfDateTest(unittest.TestCase):
    def test_lsf_10_date(self):
        self.assertEqual(parse_lsf_date('Mon Jan 15 08:00:00 2024'), '2024-01-15 08:00:00')

    def test_space_padded_day(self):
        self.assertEqual(parse_lsf_date('Mon Jan  1 09:00:00 2024'), '2024-01-01 09:00:00')
        self.assertEqual(parse_lsf_date('Jan  5 08:00:00 2024'), '2024-01-05 08:00:00')

    def test_without_seconds(self):
        self.assertEqual(parse_lsf_date('Fri Jan  5 08:01 2024'), '2024-01-05 08:01:00')
        self.assertEqual(parse_lsf_date('Jan 5 08:01 2024'), '2024-01-05 08:01:00')

    def test_numeric_dates(self):
        self.assertEqual(parse_lsf_date('2024/01/05 09:00:00'), '2024-01-05 09:00:00')
        self.assertEqual(parse_lsf_date('2024-01-06 10:00:00'), '2024-01-06 10:00:00')

    def test_not_reported_or_unreadable_is_blank(self):
        for value in ('', '  ', '-', 'Not available', 'Unknown', 'soon', 'Mon Jan 15 08:00:00'):
            self.assertEqual(parse_lsf_date(value), '', value)


class LsfMemMbTest(unittest.TestCase):
    def test_mb_with_and_without_unit(self):
        self.assertEqual(lsf_mem_mb('44171 MB'), '44171')
        self.assertEqual(lsf_mem_mb('44171MB'), '44171')
        self.assertEqual(lsf_mem_mb('44171'), '44171')
        self.assertEqual(lsf_mem_mb('44171 Mbytes'), '44171')

    def test_other_units_are_1024_based(self):
        self.assertEqual(lsf_mem_mb('43.1 GB'), '44134')
        self.assertEqual(lsf_mem_mb('44 Gbytes'), '45056')
        self.assertEqual(lsf_mem_mb('2048 KB'), '2')
        self.assertEqual(lsf_mem_mb('1 TB'), '1048576')

    def test_no_number_is_blank(self):
        for value in ('', '-', 'MB'):
            self.assertEqual(lsf_mem_mb(value), '', value)


class LsfElapsedSecondsTest(unittest.TestCase):
    def test_seconds(self):
        self.assertEqual(lsf_elapsed_seconds('99.9 sec'), '99')
        self.assertEqual(lsf_elapsed_seconds('312 sec.'), '312')

    def test_hh_mm_ss(self):
        self.assertEqual(lsf_elapsed_seconds('01:02:03'), '3723')
        self.assertEqual(lsf_elapsed_seconds('0:0:59.9'), '59')

    def test_unreadable_is_blank(self):
        for value in ('', 'soon', '1:2', 'aa:bb:cc', 'about sec'):
            self.assertEqual(lsf_elapsed_seconds(value), '', value)


class ParseJobHeaderTest(unittest.TestCase):
    def test_id_user_and_name(self):
        line = ('Job <1001>, Job Name <train_model>, User <alice>, Project <proj_a>, '
                'Application <default>, Command <python train.py>')
        self.assertEqual(parse_job_header(line),
                         {'job_id': '1001', 'user': 'alice', 'job_name': 'train_model'})

    def test_missing_parts_are_left_out(self):
        self.assertEqual(parse_job_header('Job <3004>, User <kim>'),
                         {'job_id': '3004', 'user': 'kim'})
        self.assertEqual(parse_job_header('Job <abc>, Job Name <noid>'), {'job_name': 'noid'})


class SplitBhistFieldTest(unittest.TestCase):
    def test_key_and_value(self):
        self.assertEqual(split_bhist_field('Queue: gpu'), ('Queue', 'gpu'))
        self.assertEqual(split_bhist_field('Submitted Time: Mon Jan 15 08:00:00 2024'),
                         ('Submitted Time', 'Mon Jan 15 08:00:00 2024'))
        self.assertEqual(split_bhist_field(' RESOURCE USAGE:'), ('RESOURCE USAGE', ''))

    def test_not_a_field(self):
        self.assertIsNone(split_bhist_field('no colon here'))
        self.assertIsNone(split_bhist_field(': starts with a colon'))
        # Continuation lines are indented 20 or more spaces
        self.assertIsNone(split_bhist_field(' ' * 20 + 'Queue: gpu'))

    def test_key_shorter_than_40_characters(self):
        self.assertEqual(split_bhist_field('k' * 39 + ': v'), ('k' * 39, 'v'))
        self.assertIsNone(split_bhist_field('k' * 40 + ': v'))


class ApplyBhistFieldTest(unittest.TestCase):
    def test_user_and_queue_drop_angle_brackets(self):
        self.assertEqual(fields('User: <ivy>', 'Queue: <short>'), {'user': 'ivy', 'queue': 'short'})
        self.assertEqual(fields('User: ivy', 'Queue: short'), {'user': 'ivy', 'queue': 'short'})

    def test_project_name_is_account_and_qos(self):
        self.assertEqual(fields('Project Name: proj_a'), {'account': 'proj_a', 'qos': 'proj_a'})

    def test_service_class_is_qos_only_without_project(self):
        self.assertEqual(fields('Service Class: sc1')['qos'], 'sc1')
        self.assertEqual(fields('Project Name: proj_a', 'Service Class: sc1')['qos'], 'proj_a')

    def test_priority_number(self):
        self.assertEqual(fields('Priority: 50.5 high')['priority'], '50.5')
        self.assertNotIn('priority', fields('Priority: high'))

    def test_processors_requested(self):
        self.assertEqual(fields('Processors Requested: 16 Task(s)')['cpus_req'], '16')
        self.assertEqual(fields('Processors Requested: 8 Processors')['cpus_req'], '8')
        self.assertEqual(fields('Processors Requested: 2')['cpus_req'], '2')
        self.assertNotIn('cpus_req', fields('Processors Requested: lots'))

    def test_requested_resources(self):
        record = fields('Requested Resources: rusage[mem=65536,duration=1h] span[hosts=1]')
        self.assertEqual(record['mem_req'], '65536')
        self.assertEqual(record['nodes'], '1')
        self.assertEqual(record['span'], 'hosts=1')
        record = fields('Requested Resources: select[mem>100] rusage[mem=4000:duration=5]')
        self.assertEqual(record['mem_req'], '4000')
        self.assertNotIn('nodes', record)

    def test_execution_hosts_counts_each_host_once(self):
        record = fields('Execution Hosts: <h1>*4 <h2>*4 <h3>*2 <h1>*1')
        self.assertEqual(sorted(record['nodelist'].split(',')), ['h1', 'h2', 'h3'])
        self.assertEqual(record['nodes'], '3')

    def test_execution_hosts_replace_requested_host_count(self):
        record = fields('Requested Resources: span[hosts=1]', 'Execution Hosts: <a>*2 <b>*2')
        self.assertEqual(record['nodes'], '2')

    def test_memory_used(self):
        self.assertEqual(fields('MAX MEM: 44171 MB')['mem_used'], '44171')
        # LSF 9.x name
        self.assertEqual(fields('Memory Utilized: 1.5 GB')['mem_used'], '1536')
        self.assertNotIn('mem_used', fields('MAX MEM: -'))

    def test_cpu_and_elapsed_time(self):
        self.assertEqual(fields('CPU time: 8134.22 sec.')['cpu_time_used'], '8134.22')
        self.assertEqual(fields('CPU time: 12 sec.')['cpu_time_used'], '12.0')
        self.assertEqual(fields('Wall elapsed time: 01:02:03')['walltime_used'], '3723')
        self.assertEqual(fields('Elapsed time: 99.9 sec')['walltime_used'], '99')
        self.assertNotIn('walltime_used', fields('Elapsed time: 1:2'))

    def test_lsf_10_and_9_time_field_names(self):
        lsf10 = fields('Submitted Time: Mon Jan 15 08:00:00 2024',
                       'Started: Mon Jan 15 08:05:12 2024',
                       'Completed: Mon Jan 15 10:20:30 2024')
        lsf9 = fields('Submit Time: Mon Jan 15 08:00:00 2024',
                      'Dispatched: Mon Jan 15 08:05:12 2024',
                      'Done: Mon Jan 15 10:20:30 2024')
        expected = {'submit_time': '2024-01-15 08:00:00',
                    'start_time': '2024-01-15 08:05:12',
                    'end_time': '2024-01-15 10:20:30'}
        self.assertEqual(lsf10, expected)
        self.assertEqual(lsf9, expected)
        self.assertEqual(fields('Finish Time: Mon Jan  1 09:03:45 2024')['end_time'],
                         '2024-01-01 09:03:45')

    def test_first_start_time_is_kept(self):
        record = fields('Dispatched: Fri Jan  5 08:01 2024', 'Started: Fri Jan  5 08:02:00 2024')
        self.assertEqual(record['start_time'], '2024-01-05 08:01:00')

    def test_unreadable_date_sets_nothing(self):
        self.assertEqual(fields('Started: -', 'Started: Not available', 'Completed: Unknown'), {})
        record = fields('Completed: Mon Jan 15 10:20:30 2024', 'Completed: Unknown')
        self.assertEqual(record['end_time'], '2024-01-15 10:20:30')

    def test_status_and_exit_code(self):
        self.assertEqual(fields('Status: EXIT', 'Exit Code: 130'),
                         {'status': 'EXIT', 'exit_status': '130'})

    def test_other_fields_are_ignored(self):
        self.assertEqual(fields('Execution Home: /home/a', 'Execution CWD: /tmp',
                                'Run time: 8118 sec.', 'Mon Jan 15 08: 00:00 2024'), {})


BHIST = """\
Job <1001>, Job Name <train_model>, User <alice>, Project <proj_a>
Mon Jan 15 08:00:00 2024: Submitted from host <login01>, to Queue <gpu>;

User Group: physics
Queue: gpu
Submitted Time: Mon Jan 15 08:00:00 2024
Started: Mon Jan 15 08:05:12 2024
Completed: Mon Jan 15 10:20:30 2024
Execution Hosts: <gpu-node01>*16
Status: DONE

Summary of time in seconds spent in various states:
  PEND     PSUSP    RUN      USUSP    SSUSP    UNKWN    TOTAL
  312      0        8118     0        0        0        8430
------------------------------------------------------------------------------

Job <1002>, Job Name <inference>, User <bob>
Queue: short
                        Status: continuation, not a field
Status: EXIT
"""


class ParseBhistRecordsTest(unittest.TestCase):
    def test_one_record_per_job(self):
        records = parse_bhist_records(BHIST.splitlines(True))
        self.assertEqual([r['job_id'] for r in records], ['1001', '1002'])
        self.assertEqual(records[0]['user'], 'alice')
        self.assertEqual(records[0]['group'], 'physics')
        self.assertEqual(records[0]['nodelist'], 'gpu-node01')
        self.assertEqual(records[0]['end_time'], '2024-01-15 10:20:30')
        self.assertEqual(records[1], {'job_id': '1002', 'user': 'bob', 'job_name': 'inference',
                                      'queue': 'short', 'status': 'EXIT'})

    def test_summary_table_is_skipped(self):
        records = parse_bhist_records(BHIST.splitlines(True))
        self.assertNotIn('PEND', records[0])
        self.assertEqual(records[0]['status'], 'DONE')

    def test_block_without_job_id_is_dropped(self):
        text = ('Preamble: before any job\n'
                'Job <abc>, Job Name <noid>\nUser Group: lost\n'
                'Job <7>, User <kim>\nQueue: q\n')
        records = parse_bhist_records(text.splitlines(True))
        self.assertEqual(records, [{'job_id': '7', 'user': 'kim', 'queue': 'q'}])

    def test_empty_input(self):
        self.assertEqual(parse_bhist_records([]), [])
        self.assertEqual(parse_bhist_records(['\n', '   \n']), [])

    def test_fixtures(self):
        with open(os.path.join(FIXTURES, 'bhist_l.txt')) as f:
            records = parse_bhist_records(f)
        self.assertEqual([r['job_id'] for r in records], ['1001', '1002', '1003'])
        self.assertEqual(records[0]['cpus_req'], '16')
        self.assertEqual(records[0]['mem_req'], '65536')
        self.assertEqual(records[0]['mem_used'], '44171')
        self.assertEqual(records[1]['exit_status'], '1')

        with open(os.path.join(FIXTURES, 'bhist_l_9x.txt')) as f:
            records = parse_bhist_records(f)
        self.assertEqual(records[0]['submit_time'], '2024-01-15 10:00:00')
        self.assertEqual(records[0]['end_time'], '2024-01-15 12:02:15')
        self.assertEqual(records[0]['mem_used'], '28672')
        self.assertEqual(records[1]['submit_time'], '2024-01-01 09:00:00')


class JobOutputRowTest(unittest.TestCase):
    def test_every_column_and_nothing_else(self):
        row = job_output_row({'job_id': '1', 'user': 'a', 'command': 'sleep 1', 'span': 'hosts=1'},
                             'lsf', '10.1')
        self.assertEqual(list(row), FIELDNAMES)
        self.assertEqual(row['scheduler'], 'lsf')
        self.assertEqual(row['scheduler_version'], '10.1')
        self.assertEqual(row['user'], 'a')

    def test_missing_values_stay_blank(self):
        row = job_output_row({'job_id': '1'}, 'lsf', '10.1')
        for column in ('group', 'cpus_req', 'nodes', 'mem_used', 'walltime_used'):
            self.assertEqual(row[column], '', column)


if __name__ == '__main__':
    unittest.main()
