"""sjexport.lsf_jobs: bhist -l and bacct -l parsing."""
import os
import stat
import tempfile
import unittest
from datetime import datetime

from sjexport.lsf_jobs import (
    FIELDNAMES,
    SqliteIndex,
    apply_event,
    guess_year,
    index_accounting,
    iter_bhist_records,
    iter_merged,
    job_output_row,
    lsf_mem_mb,
    merge_accounting,
    ordered_hosts,
    parse_bhist_records,
    parse_job_header,
    parse_lsf_date,
    range_end,
    rusage_mem,
    unwrap_lines,
)

FIXTURES = os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', 'fixtures', 'lsf')
REF = datetime(2024, 1, 16)


def fixture(name):
    with open(os.path.join(FIXTURES, name)) as f:
        return parse_bhist_records(f, REF)


def events(*lines):
    """Apply 'time: event' pairs to a new record and return it."""
    record = {}
    for when, what in lines:
        apply_event(record, when, what, REF)
    return record


class ParseLsfDateTest(unittest.TestCase):
    def test_with_year(self):
        self.assertEqual(parse_lsf_date('Mon Jan 15 08:00:00 2024'), '2024-01-15 08:00:00')
        self.assertEqual(parse_lsf_date('Mon Jan  1 09:00:00 2024'), '2024-01-01 09:00:00')
        self.assertEqual(parse_lsf_date('Jan  5 08:00:00 2024'), '2024-01-05 08:00:00')

    def test_without_seconds(self):
        self.assertEqual(parse_lsf_date('Fri Jan  5 08:01 2024'), '2024-01-05 08:01:00')

    def test_numeric_dates(self):
        self.assertEqual(parse_lsf_date('2024/01/05 09:00:00'), '2024-01-05 09:00:00')
        self.assertEqual(parse_lsf_date('2024-01-06 10:00:00'), '2024-01-06 10:00:00')

    def test_year_from_the_weekday(self):
        # bhist's default: no year. Jan 15 was a Monday in 2018 and 2024.
        self.assertEqual(parse_lsf_date('Mon Jan 15 08:00:00', REF), '2024-01-15 08:00:00')
        self.assertEqual(parse_lsf_date('Mon Jan 15 08:00:00', datetime(2023, 6, 1)),
                         '2018-01-15 08:00:00')
        self.assertEqual(parse_lsf_date('Sun Dec 31 23:50:00', REF), '2023-12-31 23:50:00')

    def test_year_without_a_weekday_is_the_latest_before_the_range_end(self):
        self.assertEqual(parse_lsf_date('Dec 20 10:00:00', REF), '2023-12-20 10:00:00')
        self.assertEqual(parse_lsf_date('Jan 10 10:00:00', REF), '2024-01-10 10:00:00')

    def test_not_reported_or_unreadable_is_blank(self):
        for value in ('', '  ', None, '-', 'Not available', 'Unknown', 'soon',
                      'Xyz Jan 15 08:00:00', 'Mon Foo 15 08:00:00', 'Mon Jan 32 08:00:00 2024'):
            self.assertEqual(parse_lsf_date(value, REF), '', value)


class GuessYearTest(unittest.TestCase):
    def test_leap_day(self):
        self.assertEqual(guess_year(2, 29, 0, REF), 2016)                  # a Monday
        self.assertEqual(guess_year(2, 29, 3, datetime(2024, 3, 1)), 2024)  # a Thursday

    def test_up_to_a_week_after_the_range_end(self):
        self.assertEqual(guess_year(1, 20, None, REF), 2024)
        self.assertEqual(guess_year(1, 30, None, REF), 2023)


class RangeEndTest(unittest.TestCase):
    def test_end_of_the_given_day(self):
        self.assertEqual(range_end('2024/01/15'), datetime(2024, 1, 16))

    def test_missing_or_unreadable_is_now(self):
        for value in (None, '', '01/15/2024'):
            self.assertLess(abs((range_end(value) - datetime.now()).total_seconds()), 60)


class LsfMemMbTest(unittest.TestCase):
    def test_bhist_units(self):
        self.assertEqual(lsf_mem_mb('44171 Mbytes'), '44171')
        self.assertEqual(lsf_mem_mb('7.8 Gbytes'), str(int(7.8 * 1024)))
        self.assertEqual(lsf_mem_mb('2048 Kbytes'), '2')
        self.assertEqual(lsf_mem_mb('1 Tbytes'), str(1024 * 1024))

    def test_bacct_units_and_bare_numbers(self):
        self.assertEqual(lsf_mem_mb('43G'), str(43 * 1024))
        self.assertEqual(lsf_mem_mb('0K'), '0')
        self.assertEqual(lsf_mem_mb('512'), '512')

    def test_no_number_is_blank(self):
        for value in ('', None, '-', 'MB', '.'):
            self.assertEqual(lsf_mem_mb(value), '', value)


class UnwrapLinesTest(unittest.TestCase):
    def test_continuations_are_joined_without_adding_spaces(self):
        lines = ['Mon Jan 15 08:00:00: Submitted from host <login01>, to Queue <gpu>, CWD <$HO\n',
                 ' ' * 21 + 'ME>, 16 Task(s);\n',
                 'Mon Jan 15 08:05:12: Starting (Pid 1); \n']
        self.assertEqual(list(unwrap_lines(lines)), [
            'Mon Jan 15 08:00:00: Submitted from host <login01>, to Queue <gpu>, CWD <$HOME>, 16 Task(s);',
            'Mon Jan 15 08:05:12: Starting (Pid 1);'])

    def test_a_space_at_the_break_is_kept(self):
        lines = ['Job <1>, User <a>, Command \n', ' ' * 21 + '<x>\n', ' ' * 21 + ' y\n']
        self.assertEqual(list(unwrap_lines(lines)), ['Job <1>, User <a>, Command <x> y'])

    def test_shallower_indents_are_their_own_lines(self):
        self.assertEqual(list(unwrap_lines(['MEMORY USAGE:\n', '  PEND  RUN\n'])),
                         ['MEMORY USAGE:', '  PEND  RUN'])


class ParseJobHeaderTest(unittest.TestCase):
    def test_fields(self):
        self.assertEqual(
            parse_job_header('Job <1001>, Job Name <train>, User <alice>, Project <proj_a>, '
                             'User Group <physics>, Service Class <gold>, Job Priority <50>, '
                             'Command <run>'),
            {'job_id': '1001', 'job_name': 'train', 'user': 'alice', 'account': 'proj_a',
             'group': 'physics', 'qos': 'gold', 'priority': '50'})

    def test_bacct_status_and_queue(self):
        self.assertEqual(parse_job_header('Job <7>, User <a>, Status <EXIT>, Queue <normal>, Command <x>'),
                         {'job_id': '7', 'user': 'a', 'status': 'EXIT', 'queue': 'normal'})

    def test_array_element(self):
        self.assertEqual(parse_job_header('Job <1004[2]>, Job Name <sweep[1-4]>')['job_id'], '1004[2]')

    def test_the_command_is_not_read(self):
        self.assertEqual(parse_job_header('Job <1>, User <a>, Command <echo User <b>, Queue <q>>'),
                         {'job_id': '1', 'user': 'a'})

    def test_not_a_header(self):
        for line in ('Job <abc>, User <a>', 'Mon Jan 15 08:00:00: Job <1> done', ' Job <1>'):
            self.assertIsNone(parse_job_header(line), line)


class RusageMemTest(unittest.TestCase):
    def test_values_as_written(self):
        self.assertEqual(rusage_mem('rusage[mem=65536,duration=1h] span[hosts=1]'), '65536')
        self.assertEqual(rusage_mem('rusage[mem=4GB]'), '4GB')
        self.assertEqual(rusage_mem('rusage[swp=10:mem=4096.00]'), '4096')
        self.assertEqual(rusage_mem('rusage[mem=1.5g]'), '1.5G')

    def test_only_inside_rusage(self):
        self.assertEqual(rusage_mem('select[mem>4000] order[mem]'), '')
        self.assertEqual(rusage_mem('select[mem=4000] rusage[ut=1]'), '')


class OrderedHostsTest(unittest.TestCase):
    def test_counts_and_repeats(self):
        self.assertEqual(ordered_hosts('<4*node102> <4*node101>'), ['node102', 'node101'])
        self.assertEqual(ordered_hosts('<n1> <n1> <n2> <n1>'), ['n1', 'n2'])
        self.assertEqual(ordered_hosts('no hosts'), [])


class ApplyEventTest(unittest.TestCase):
    def test_submitted(self):
        self.assertEqual(
            events(('Mon Jan 15 08:00:00', 'Submitted from host <login01>, to Queue <gpu>, CWD <$HOME>, '
                    '16 Task(s), Requested Resources <select[mem>1] rusage[mem=65536,duration=1h]>;')),
            {'submit_time': '2024-01-15 08:00:00', 'queue': 'gpu', 'cpus_req': '16', 'mem_req': '65536'})

    def test_lsf_9_processors_requested(self):
        self.assertEqual(events(('Mon Jan 15 08:00:00', 'Submitted from host <h>, to Queue <q>, '
                                 '8 Processors Requested;'))['cpus_req'], '8')

    def test_dispatched(self):
        record = events(('Mon Jan 15 09:01:05', 'Dispatched 8 Task(s) on Host(s) <4*n2> <4*n1>, '
                         'Allocated 8 Slot(s) on Host(s) <4*n2> <4*n1>, Effective RES_REQ '
                         '<select[type == local] rusage[mem=4096.00] >;'))
        self.assertEqual(record, {'start_time': '2024-01-15 09:01:05', 'nodelist': 'n2,n1',
                                  'nodes': '2', '_effective_mem_req': '4096'})
        self.assertEqual(events(('Mon Jan 15 09:01:05', 'Dispatched to <n9>;'))['nodelist'], 'n9')
        self.assertNotIn('cpus_req', record)

    def test_requeued_job_keeps_the_last_run(self):
        record = events(('Mon Jan 15 09:00:00', 'Dispatched to <n1>;'),
                        ('Mon Jan 15 09:10:00', 'Exited with exit code 1. The CPU time used is 5.0 seconds;'),
                        ('Mon Jan 15 09:20:00', 'Dispatched to <n2>;'),
                        ('Mon Jan 15 10:00:00', 'Done successfully. The CPU time used is 90.0 seconds;'))
        self.assertEqual((record['start_time'], record['end_time'], record['nodelist']),
                         ('2024-01-15 09:20:00', '2024-01-15 10:00:00', 'n2'))
        self.assertEqual((record['status'], record['exit_status'], record['cpu_time_used']),
                         ('DONE', '0', '90.0'))

    def test_endings(self):
        self.assertEqual(events(('Mon Jan 15 10:00:00', 'Exited with exit code 3.'))['exit_status'], '3')
        killed = events(('Mon Jan 15 10:00:00', 'Exited by signal 9. The CPU time used is 1.0 seconds;'),
                        ('Mon Jan 15 10:00:00', 'Completed <exit>; TERM_MEMLIMIT: job killed.'))
        self.assertEqual((killed['status'], killed['exit_status']), ('EXIT', ''))
        self.assertEqual(events(('Mon Jan 15 10:00:00', 'Completed <done>.'))['status'], 'DONE')

    def test_switched_queue(self):
        record = events(('Mon Jan 15 07:30:00', 'Submitted from host <h>, to Queue <normal>;'),
                        ('Mon Jan 15 07:31:10', 'Switched to Queue <bigmem> by user or administrator <c>;'))
        self.assertEqual(record['queue'], 'bigmem')

    def test_post_job_process_is_not_the_end(self):
        self.assertEqual(events(('Mon Jan 15 10:00:01', 'Post job process done successfully;')), {})


class ParseBhistRecordsTest(unittest.TestCase):
    def test_lsf_10_fixture(self):
        records = fixture('bhist_l.txt')
        self.assertEqual([r['job_id'] for r in records], ['1001', '1002', '1003', '1004[2]', '1005'])
        self.assertEqual(records[0], {
            'job_id': '1001', 'job_name': 'train_model', 'user': 'alice', 'account': 'proj_a',
            'group': 'physics', 'queue': 'gpu', 'cpus_req': '16', 'mem_req': '65536',
            'submit_time': '2024-01-15 08:00:00', 'start_time': '2024-01-15 08:05:12',
            'end_time': '2024-01-15 10:20:30', 'nodelist': 'gpu-node01', 'nodes': '1',
            'status': 'DONE', 'exit_status': '0', 'cpu_time_used': '8134.2', 'mem_used': '44171',
            'walltime_used': '8118'})

    def test_a_job_named_summary_is_kept(self):
        carol = fixture('bhist_l.txt')[2]
        self.assertEqual((carol['job_name'], carol['queue'], carol['status']),
                         ('SUMMARY_report', 'bigmem', 'EXIT'))

    def test_memory_from_usage_samples_when_there_is_no_max_mem(self):
        self.assertEqual(fixture('bhist_l.txt')[3]['mem_used'], '512')

    def test_killed_while_pending(self):
        erin = fixture('bhist_l.txt')[4]
        self.assertEqual((erin['status'], erin['walltime_used'], erin['cpus_req']), ('EXIT', '0', '4'))
        for column in ('start_time', 'nodes', 'nodelist', 'exit_status', 'mem_used'):
            self.assertNotIn(column, erin)

    def test_lsf_9_fixture_without_years(self):
        records = fixture('bhist_l_9x.txt')
        self.assertEqual([(r['submit_time'], r['end_time']) for r in records], [
            ('2024-01-15 10:00:00', '2024-01-15 12:02:15'),
            ('2024-01-01 09:00:00', '2024-01-01 09:03:45'),
            ('2023-12-31 23:50:00', '2024-01-01 00:30:00')])
        self.assertEqual((records[0]['nodelist'], records[0]['nodes'], records[0]['mem_used']),
                         ('node101', '1', '28672'))

    def test_bacct_fixture(self):
        records = fixture('bacct_l.txt')
        self.assertEqual([r['job_id'] for r in records], ['1001', '1006'])
        self.assertEqual(records[0]['cpu_time_used'], '8134.22')  # from the table, no event
        self.assertEqual(records[1]['mem_used'], '2048')
        self.assertEqual(records[1]['status'], 'EXIT')
        self.assertNotIn('walltime_used', records[1])

    def test_effective_mem_req_only_without_a_request(self):
        records = parse_bhist_records([
            'Job <1>, User <a>\n',
            'Mon Jan 15 08:00:00: Submitted from host <h>, to Queue <q>;\n',
            'Mon Jan 15 08:00:05: Dispatched to <n>, Effective RES_REQ <rusage[mem=100.00] >;\n'], REF)
        self.assertEqual(records[0]['mem_req'], '100')
        self.assertNotIn('_effective_mem_req', records[0])

    def test_text_outside_a_job_is_ignored(self):
        self.assertEqual(parse_bhist_records(['No matching job found\n']), [])
        self.assertEqual(parse_bhist_records([]), [])


class MergeAccountingTest(unittest.TestCase):
    def test_fills_blanks_and_adds_jobs(self):
        merged = merge_accounting(fixture('bhist_l.txt'), fixture('bacct_l.txt'))
        self.assertEqual([r['job_id'] for r in merged], ['1001', '1002', '1003', '1004[2]', '1005', '1006'])
        self.assertEqual(merged[0]['cpu_time_used'], '8134.2')   # bhist's value is kept
        self.assertEqual(merged[0]['mem_used'], '44171')

    def test_blank_values_are_filled(self):
        merged = merge_accounting([{'job_id': '1', 'mem_used': ''}], [{'job_id': '1', 'mem_used': '5'}])
        self.assertEqual(merged, [{'job_id': '1', 'mem_used': '5'}])

    def test_a_repeated_bacct_job_fills_the_first(self):
        merged = merge_accounting([], [{'job_id': '7', 'mem_used': '', 'queue': 'q'},
                                       {'job_id': '7', 'mem_used': '9', 'queue': 'other'}])
        self.assertEqual(merged, [{'job_id': '7', 'mem_used': '9', 'queue': 'q'}])

    def test_bhist_streams_through(self):
        # iter_merged reads bhist's records one at a time and empties the index
        index = index_accounting([{'job_id': '2', 'mem_used': '5'}, {'job_id': '3', 'mem_used': '6'}])
        read = []

        def bhist():
            for job_id in ('1', '2'):
                read.append(job_id)
                yield {'job_id': job_id}
        merged = iter_merged(bhist(), index)
        self.assertEqual(next(merged), {'job_id': '1'})
        self.assertEqual(read, ['1'])  # not read ahead
        self.assertEqual(list(merged), [{'job_id': '2', 'mem_used': '5'},
                                        {'job_id': '3', 'mem_used': '6'}])
        self.assertEqual(len(index), 0)

    def test_on_disk_index_merges_the_same(self):
        bhist, bacct = fixture('bhist_l.txt'), fixture('bacct_l.txt')
        in_memory = list(iter_merged(fixture('bhist_l.txt'), index_accounting(bacct)))
        index = index_accounting(fixture('bacct_l.txt'), on_disk=True)
        self.assertIsInstance(index, SqliteIndex)
        try:
            self.assertEqual(list(iter_merged(bhist, index)), in_memory)
        finally:
            index.close()

    def test_on_disk_index(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        index = SqliteIndex([{'job_id': '5', 'mem_used': ''}, {'job_id': '2', 'mem_used': '1'},
                             {'job_id': '5', 'mem_used': '7', 'queue': 'q'}], directory=tmp.name)
        path = index.path
        self.assertEqual(stat.S_IMODE(os.stat(path).st_mode), 0o600)
        self.assertEqual(len(index), 2)
        self.assertIsNone(index.pop('9'))
        self.assertEqual(index.pop('2'), {'job_id': '2', 'mem_used': '1'})
        self.assertIsNone(index.pop('2'))
        # The repeated job keeps its place and has the second record's values
        self.assertEqual(list(index.drain()), [{'job_id': '5', 'mem_used': '7', 'queue': 'q'}])
        self.assertEqual(len(index), 0)
        index.close()
        index.close()
        self.assertFalse(os.path.exists(path))

    def test_on_disk_index_is_removed_on_error(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)

        def broken():
            yield {'job_id': '1'}
            raise ValueError('bad bacct')
        with self.assertRaises(ValueError):
            SqliteIndex(broken(), directory=tmp.name)
        self.assertEqual(os.listdir(tmp.name), [])

    def test_iter_bhist_records_is_lazy(self):
        with open(os.path.join(FIXTURES, 'bhist_l.txt')) as f:
            records = iter_bhist_records(f, REF)
            self.assertEqual(next(records)['job_id'], '1001')
            self.assertFalse(f.closed)


class JobOutputRowTest(unittest.TestCase):
    def test_every_column_and_nothing_else(self):
        row = job_output_row({'job_id': '1', 'user': 'a', 'extra': 'x'}, 'lsf', '10.1')
        self.assertEqual(list(row), FIELDNAMES)
        self.assertEqual((row['scheduler'], row['scheduler_version'], row['user']), ('lsf', '10.1', 'a'))

    def test_missing_values_stay_blank(self):
        row = job_output_row({'job_id': '1'}, 'lsf', '10.1')
        for column in ('group', 'cpus_req', 'nodes', 'mem_used', 'walltime_used'):
            self.assertEqual(row[column], '', column)


if __name__ == '__main__':
    unittest.main()
