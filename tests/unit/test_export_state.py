"""sjexport.export_state: the state file for --incremental."""
import io
import json
import os
import stat
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from datetime import datetime

from utc import setUpModule, tearDownModule  # noqa: F401

from sjexport.export_state import (
    StateError,
    covered_epoch,
    days_before,
    end_key,
    keep_ended,
    load_state,
    main,
    next_start,
    save_state,
)


class StateTestCase(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.state = os.path.join(self.tmp.name, 'state.json')

    def write(self, data):
        with open(self.state, 'w', encoding='utf-8') as fh:
            fh.write(data if isinstance(data, str) else json.dumps(data))

    def run_main(self, *args):
        out, err = io.StringIO(), io.StringIO()
        with redirect_stdout(out), redirect_stderr(err):
            rc = main(['export_state'] + list(args))
        return rc, out.getvalue(), err.getvalue()


class SaveLoadTest(StateTestCase):
    def test_round_trip(self):
        now = datetime(2024, 2, 1, 6, 0, 12)
        save_state(self.state, 'slurm', '2024-01-31T23:59:59', '/x/jobs.csv', '12', now=now)
        with open(self.state, encoding='utf-8') as fh:
            raw = json.load(fh)
        self.assertEqual(raw, {
            'format': 'sjexport-state', 'version': 1, 'scheduler': 'slurm',
            'covered_until': '2024-01-31T23:59:59', 'last_run': '2024-02-01T06:00:12',
            'last_output': 'jobs.csv', 'records': 12})
        state = load_state(self.state, 'slurm')
        self.assertEqual(state['covered_until'], datetime(2024, 1, 31, 23, 59, 59))

    def test_file_is_owner_only_and_replaced(self):
        save_state(self.state, 'pbs', '2024-01-31T23:59:59', 'a.csv', 1)
        save_state(self.state, 'pbs', '2024-02-29T23:59:59', 'b.csv', 2)
        self.assertEqual(stat.S_IMODE(os.stat(self.state).st_mode), 0o600)
        self.assertEqual(load_state(self.state, 'pbs')['last_output'], 'b.csv')
        self.assertEqual(os.listdir(self.tmp.name), ['state.json'])  # no temp files left

    def test_epoch(self):
        save_state(self.state, 'htcondor', '@1706745599', 'h.csv', 0)
        state = load_state(self.state, 'htcondor')
        self.assertEqual(state['covered_until'], datetime(2024, 1, 31, 23, 59, 59))
        self.assertEqual(covered_epoch(state), 1706745599)
        self.assertEqual(state['covered_until_epoch'], 1706745599)

    def test_epoch_is_used_as_saved(self):
        # Not recomputed from the local time, which can be ambiguous
        save_state(self.state, 'htcondor', '@1706745599', 'h.csv', 0)
        with open(self.state, encoding='utf-8') as fh:
            raw = json.load(fh)
        raw['covered_until_epoch'] = 1706745000
        self.write(raw)
        self.assertEqual(covered_epoch(load_state(self.state, 'htcondor')), 1706745000)

    def test_day_states_have_no_epoch(self):
        save_state(self.state, 'slurm', '2024-01-31T23:59:59', 'a.csv', 1)
        self.assertNotIn('covered_until_epoch', load_state(self.state, 'slurm'))

    def test_bad_epoch(self):
        with self.assertRaises(ValueError):
            save_state(self.state, 'htcondor', '@-5', 'h.csv', 0)
        with self.assertRaises(ValueError):
            save_state(self.state, 'htcondor', '@soon', 'h.csv', 0)
        for value in ('1706745599', -1, True, 1.5):
            with self.subTest(value=value):
                self.write({'format': 'sjexport-state', 'version': 1, 'scheduler': 'htcondor',
                            'covered_until': '2024-01-31T23:59:59', 'covered_until_epoch': value})
                with self.assertRaises(StateError):
                    load_state(self.state, 'htcondor')

    def test_malformed_time_is_refused(self):
        with self.assertRaises(ValueError):
            save_state(self.state, 'slurm', '2024-01-31', 'a.csv', 1)
        self.assertFalse(os.path.exists(self.state))

    def test_missing_file(self):
        self.assertIsNone(load_state(self.state, 'slurm'))


class BadStateTest(StateTestCase):
    def assert_bad(self, data, scheduler='slurm'):
        self.write(data)
        with self.assertRaises(StateError):
            load_state(self.state, scheduler)

    def test_not_json(self):
        self.assert_bad('{not json')

    def test_not_a_state_file(self):
        self.assert_bad([1, 2])
        self.assert_bad({'format': 'other', 'version': 1, 'scheduler': 'slurm'})
        self.assert_bad({'format': 'sjexport-state', 'version': 2, 'scheduler': 'slurm',
                         'covered_until': '2024-01-31T23:59:59'})

    def test_other_scheduler(self):
        save_state(self.state, 'lsf', '2024-01-31T23:59:59', 'a.csv', 1)
        with self.assertRaisesRegex(StateError, 'lsf export, not slurm'):
            load_state(self.state, 'slurm')

    def test_bad_covered_until(self):
        for value in ('', 'yesterday', None, 5):
            with self.subTest(value=value):
                self.assert_bad({'format': 'sjexport-state', 'version': 1,
                                 'scheduler': 'slurm', 'covered_until': value})

    def test_directory(self):
        os.mkdir(self.state)
        with self.assertRaises(StateError):
            load_state(self.state, 'slurm')


class NextStartTest(StateTestCase):
    def test_day_after_in_each_format(self):
        state = {'covered_until': datetime(2024, 12, 31, 23, 59, 59)}
        self.assertEqual(next_start(state, '%Y-%m-%d'), '2025-01-01')
        self.assertEqual(next_start(state, '%Y/%m/%d'), '2025/01/01')
        self.assertEqual(next_start(state, '%Y%m%d'), '20250101')
        self.assertEqual(next_start(state, '%m/%d/%Y'), '01/01/2025')

    def test_leap_day(self):
        state = {'covered_until': datetime(2024, 2, 28, 23, 59, 59)}
        self.assertEqual(next_start(state, '%Y-%m-%d'), '2024-02-29')


class LookbackTest(StateTestCase):
    def test_days_before(self):
        self.assertEqual(days_before('01/15/2024', '%m/%d/%Y', 31), '12/15/2023')
        self.assertEqual(days_before('03/01/2024', '%m/%d/%Y', '1'), '02/29/2024')
        with self.assertRaises(ValueError):
            days_before('2024-01-15', '%m/%d/%Y', 1)

    def test_end_key(self):
        self.assertEqual(end_key('2024-01-15 10:20:30'), '2024-01-15 10:20:30')
        self.assertEqual(end_key('2024-01-15T10:20:30'), '2024-01-15 10:20:30')
        self.assertEqual(end_key(' 2024-01-15T10:20:30.5 '), '2024-01-15 10:20:30')
        for value in ('', 'Unknown', '2024-01-15', '-'):
            self.assertEqual(end_key(value), '')

    def write_csv(self, text):
        path = os.path.join(self.tmp.name, 'jobs.csv')
        with open(path, 'w', newline='', encoding='utf-8') as fh:
            fh.write(text)
        return path

    def test_keep_ended(self):
        path = self.write_csv(
            'job_id,start_time,end_time\n'
            '1,2024-01-01 00:00:00,2024-01-14 23:59:59\n'   # an earlier run has it
            '2,2023-12-20 00:00:00,2024-01-15 00:00:00\n'   # started before, ended in
            '3,2024-01-15 08:00:00,2024-01-16 23:59:59\n'
            '4,2024-01-16 08:00:00,2024-01-17 00:00:00\n'   # after the range
            '5,2024-01-16 08:00:00,\n'                      # no end time
            '"6","x","2024-01-16T12:00:00"\n'
            '7,short\n')
        self.assertEqual(keep_ended(path, '2024-01-15T00:00:00', '2024-01-16T23:59:59'), (3, 4))
        with open(path, encoding='utf-8') as fh:
            self.assertEqual([line.split(',')[0] for line in fh], ['job_id', '2', '3', '6'])
        self.assertEqual(stat.S_IMODE(os.stat(path).st_mode), 0o600)
        self.assertEqual(sorted(os.listdir(self.tmp.name)), ['jobs.csv'])

    def test_keep_ended_header_only_and_empty(self):
        self.assertEqual(keep_ended(self.write_csv('job_id,end_time\n'),
                                    '2024-01-15T00:00:00', '2024-01-15T23:59:59'), (0, 0))
        self.assertEqual(keep_ended(self.write_csv(''), '2024-01-15T00:00:00', '2024-01-15T23:59:59'),
                         (0, 0))

    def test_keep_ended_errors_leave_the_file(self):
        path = self.write_csv('job_id,start_time\n1,2024-01-15 00:00:00\n')
        with self.assertRaises(ValueError):
            keep_ended(path, '2024-01-15T00:00:00', '2024-01-15T23:59:59')
        with self.assertRaises(ValueError):
            keep_ended(path, 'today', '2024-01-15T23:59:59')
        with open(path, encoding='utf-8') as fh:
            self.assertEqual(fh.read(), 'job_id,start_time\n1,2024-01-15 00:00:00\n')
        self.assertEqual(os.listdir(self.tmp.name), ['jobs.csv'])


class MainTest(StateTestCase):
    def test_no_state_prints_nothing(self):
        self.assertEqual(self.run_main('next', self.state, 'slurm', '%Y-%m-%d'), (0, '', ''))
        self.assertEqual(self.run_main('since', self.state, 'htcondor'), (0, '', ''))

    def test_save_then_next_and_since(self):
        self.assertEqual(self.run_main('save', self.state, 'uge', '2024-01-31T23:59:59', 'u.csv', '3')[0], 0)
        self.assertEqual(self.run_main('next', self.state, 'uge', '%m/%d/%Y'), (0, '02/01/2024\n', ''))
        self.assertEqual(self.run_main('since', self.state, 'uge'), (0, '1706745599\n', ''))

    def test_bad_state_explains_the_fix(self):
        self.write('garbage')
        rc, out, err = self.run_main('next', self.state, 'slurm', '%Y-%m-%d')
        self.assertEqual((rc, out), (1, ''))
        self.assertIn('--reset', err)

    def test_bad_save(self):
        rc, _out, err = self.run_main('save', self.state, 'slurm', 'never', 'a.csv', '1')
        self.assertEqual(rc, 1)
        self.assertNotIn('--reset', err)
        rc, _out, _err = self.run_main('save', self.state, 'slurm', '2024-01-31T23:59:59', 'a.csv', 'x')
        self.assertEqual(rc, 1)

    def test_before_and_ended(self):
        self.assertEqual(self.run_main('before', '01/15/2024', '%m/%d/%Y', '31'), (0, '12/15/2023\n', ''))
        path = os.path.join(self.tmp.name, 'jobs.csv')
        with open(path, 'w', encoding='utf-8') as fh:
            fh.write('job_id,end_time\n1,2024-01-15 10:00:00\n2,\n')
        self.assertEqual(self.run_main('ended', path, '2024-01-15T00:00:00', '2024-01-15T23:59:59'),
                         (0, '1 1\n', ''))

    def test_usage(self):
        self.assertEqual(self.run_main('next', self.state)[0], 2)
        self.assertEqual(self.run_main()[0], 2)


if __name__ == '__main__':
    unittest.main()
