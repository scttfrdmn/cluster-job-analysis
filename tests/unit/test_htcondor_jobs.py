"""sjexport.htcondor_jobs: condor_history parsing."""
import os
import unittest

from utc import setUpModule, tearDownModule  # noqa: F401

from sjexport.htcondor_jobs import (
    FIELDNAMES,
    accounting_group,
    condor_time,
    cpu_time_used,
    job_output_row,
    job_status_name,
    parse_condor_history,
    parse_history_line,
    remote_hostname,
    walltime_used,
)

FIXTURES = os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', 'fixtures', 'htcondor')


class ParseHistoryLineTest(unittest.TestCase):
    HEADER = ['Owner', 'LastRemoteHost', 'ExitCode']

    def test_values_by_attribute(self):
        self.assertEqual(parse_history_line(self.HEADER, 'alice\tslot1@n1\t0\n'),
                         {'Owner': 'alice', 'LastRemoteHost': 'slot1@n1', 'ExitCode': '0'})

    def test_undefined_is_blank(self):
        self.assertEqual(parse_history_line(self.HEADER, 'alice\tundefined\tundefined\n'),
                         {'Owner': 'alice', 'LastRemoteHost': '', 'ExitCode': ''})

    def test_empty_value_inside_the_line(self):
        self.assertEqual(parse_history_line(self.HEADER, 'eve\t\t0\n'),
                         {'Owner': 'eve', 'LastRemoteHost': '', 'ExitCode': '0'})

    def test_empty_first_or_last_value(self):
        self.assertEqual(parse_history_line(self.HEADER, '\tslot1@n1\t\n'),
                         {'Owner': '', 'LastRemoteHost': 'slot1@n1', 'ExitCode': ''})
        self.assertEqual(parse_history_line(self.HEADER, '\t\t0\r\n'),
                         {'Owner': '', 'LastRemoteHost': '', 'ExitCode': '0'})

    def test_blank_or_wrong_length_line(self):
        for line in ('', '\n', '   \n', 'short\tline\n', 'a\tb\tc\td\n'):
            self.assertIsNone(parse_history_line(self.HEADER, line), line)


class ParseCondorHistoryTest(unittest.TestCase):
    def test_header_then_jobs(self):
        lines = ['ClusterId\tProcId\n', '1\t0\n', '\n', 'malformed\n', '1\t1\n']
        self.assertEqual(list(parse_condor_history(lines)),
                         [{'ClusterId': '1', 'ProcId': '0'}, {'ClusterId': '1', 'ProcId': '1'}])

    def test_empty_input(self):
        self.assertEqual(list(parse_condor_history([])), [])
        self.assertEqual(list(parse_condor_history(['ClusterId\tProcId\n'])), [])

    def test_fixture(self):
        with open(os.path.join(FIXTURES, 'condor_history.txt')) as f:
            records = list(parse_condor_history(f))
        self.assertEqual(len(records), 6)
        self.assertEqual(records[2]['RequestGPUs'], '')
        self.assertEqual(records[5]['LastRemoteHost'], '')


class CondorTimeTest(unittest.TestCase):
    def test_epoch_seconds(self):
        self.assertEqual(condor_time('1705305600'), '2024-01-15 08:00:00')
        self.assertEqual(condor_time('1705305600.7'), '2024-01-15 08:00:00')

    def test_zero_or_unreadable_is_blank(self):
        # CompletionDate 0: the job never completed
        for value in ('0', '', 'undefined', '-5', 'x', 'inf', 'nan', '1e30'):
            self.assertEqual(condor_time(value), '', value)


class JobStatusNameTest(unittest.TestCase):
    def test_codes(self):
        names = [job_status_name(str(code)) for code in range(1, 8)]
        self.assertEqual(names, ['IDLE', 'RUNNING', 'REMOVED', 'COMPLETED', 'HELD',
                                 'TRANSFERRING', 'SUSPENDED'])

    def test_unknown_code_is_kept(self):
        self.assertEqual(job_status_name('9'), '9')
        self.assertEqual(job_status_name(''), '')


class AccountingGroupTest(unittest.TestCase):
    def test_both_attributes(self):
        self.assertEqual(accounting_group({'AcctGroup': 'physics', 'AccountingGroup': 'physics.alice'}),
                         ('physics.alice', 'physics'))

    def test_subgroup(self):
        self.assertEqual(accounting_group({'AcctGroup': 'physics.theory',
                                           'AccountingGroup': 'physics.theory.alice'}),
                         ('physics.theory.alice', 'physics.theory'))
        self.assertEqual(accounting_group({'AccountingGroup': 'physics.theory.alice'}),
                         ('physics.theory.alice', 'physics.theory'))

    def test_acct_group_when_accounting_group_is_undefined(self):
        # parse_history_line turns 'undefined' into ''
        self.assertEqual(accounting_group({'AcctGroup': 'physics', 'AccountingGroup': ''}),
                         ('physics', 'physics'))
        self.assertEqual(accounting_group({'AcctGroup': 'physics.theory', 'AccountingGroup': ''}),
                         ('physics.theory', 'physics.theory'))
        self.assertEqual(accounting_group({'AcctGroup': 'physics'}), ('physics', 'physics'))

    def test_accounting_group_without_a_dot_has_no_user_part(self):
        self.assertEqual(accounting_group({'AccountingGroup': 'physics', 'AcctGroup': ''}),
                         ('physics', ''))

    def test_not_reported(self):
        self.assertEqual(accounting_group({}), ('', ''))
        self.assertEqual(accounting_group({'AcctGroup': '', 'AccountingGroup': ''}), ('', ''))


class RemoteHostnameTest(unittest.TestCase):
    def test_slot_and_port_are_removed(self):
        self.assertEqual(remote_hostname('slot1@gpu-node01.cluster.example.edu'),
                         'gpu-node01.cluster.example.edu')
        self.assertEqual(remote_hostname('slot1_2@host.example:9618'), 'host.example')

    def test_plain_hostname(self):
        self.assertEqual(remote_hostname('node301'), 'node301')
        self.assertEqual(remote_hostname(''), '')


class CpuTimeUsedTest(unittest.TestCase):
    def test_cumulative_cpu_time_is_preferred(self):
        rec = {'CumulativeRemoteSysCpu': '200', 'CumulativeRemoteUserCpu': '7934.9',
               'RemoteSysCpu': '1', 'RemoteUserCpu': '1'}
        self.assertEqual(cpu_time_used(rec), '8134')

    def test_zero_system_time_is_a_value(self):
        rec = {'CumulativeRemoteSysCpu': '0', 'CumulativeRemoteUserCpu': '9',
               'RemoteSysCpu': '1.5', 'RemoteUserCpu': '2.5'}
        self.assertEqual(cpu_time_used(rec), '9')

    def test_falls_back_to_last_run(self):
        rec = {'CumulativeRemoteSysCpu': '0', 'CumulativeRemoteUserCpu': '0',
               'RemoteSysCpu': '1.5', 'RemoteUserCpu': '2.5'}
        self.assertEqual(cpu_time_used(rec), '4')
        rec = {'CumulativeRemoteSysCpu': '', 'CumulativeRemoteUserCpu': '',
               'RemoteSysCpu': '18', 'RemoteUserCpu': '280'}
        self.assertEqual(cpu_time_used(rec), '298')

    def test_unreadable_is_blank(self):
        rec = {'CumulativeRemoteSysCpu': 'x', 'CumulativeRemoteUserCpu': '1',
               'RemoteSysCpu': '', 'RemoteUserCpu': ''}
        self.assertEqual(cpu_time_used(rec), '')


class WalltimeUsedTest(unittest.TestCase):
    def test_remote_wall_clock_time_is_preferred(self):
        rec = {'RemoteWallClockTime': '8118.9', 'JobStartDate': '1705305600',
               'CompletionDate': '1705305700'}
        self.assertEqual(walltime_used(rec), '8118')

    def test_falls_back_to_start_and_completion(self):
        rec = {'RemoteWallClockTime': '0', 'JobStartDate': '1705305600',
               'CompletionDate': '1705309200'}
        self.assertEqual(walltime_used(rec), '3600')
        rec = {'RemoteWallClockTime': '', 'JobStartDate': '1705305600',
               'CompletionDate': '1705305700'}
        self.assertEqual(walltime_used(rec), '100')

    def test_never_ran_is_blank(self):
        for start, end in (('0', '0'), ('1705305600', '0'), ('', ''), ('x', '1')):
            rec = {'RemoteWallClockTime': '0', 'JobStartDate': start, 'CompletionDate': end}
            self.assertEqual(walltime_used(rec), '', (start, end))


class JobOutputRowTest(unittest.TestCase):
    HEADER = ('Owner\tAcctGroup\tAccountingGroup\tClusterId\tProcId\tJobStatus\tJobPrio\t'
              'RequestCpus\tRequestMemory\tRequestGPUs\tNumJobStarts\tLastRemoteHost\tQDate\t'
              'JobStartDate\tCompletionDate\tExitCode\tMemoryUsage\tRemoteSysCpu\tRemoteUserCpu\t'
              'RemoteWallClockTime\tCumulativeRemoteSysCpu\tCumulativeRemoteUserCpu\n')

    def job(self, line):
        rec, = parse_condor_history([self.HEADER, line])
        return job_output_row(rec, 'htcondor', '10.0')

    def test_completed_job(self):
        row = self.job('alice\tphysics\tphysics.alice\t1001\t0\t4\t0\t16\t65536\t2\t1\t'
                       'slot1@gpu-node01.cluster.example.edu\t1705305600\t1705305912\t'
                       '1705313430\t0\t45231\t200\t7934\t8118\t200\t7934\n')
        self.assertEqual(list(row), FIELDNAMES)
        self.assertEqual(row, {
            'scheduler': 'htcondor', 'scheduler_version': '10.0',
            'user': 'alice', 'group': 'physics', 'account': 'physics.alice',
            'job_id': '1001.0', 'job_name': '', 'queue': '', 'cpus_req': '16',
            'mem_req': '65536', 'gpu_req': '2', 'nodes': '',
            'nodelist': 'gpu-node01.cluster.example.edu',
            'submit_time': '2024-01-15 08:00:00', 'start_time': '2024-01-15 08:05:12',
            'end_time': '2024-01-15 10:10:30', 'exit_status': '0', 'status': 'COMPLETED',
            'mem_used': '45231', 'cpu_time_used': '8134', 'walltime_used': '8118',
            'priority': '0',
        })

    def test_held_job_that_never_ran(self):
        row = self.job('eve\tbiology\tbiology.eve\t1005\t0\t5\t0\t4\t524288\tundefined\t0\t\t'
                       '1705309200\t0\t0\t0\t0\t0\t0\t0\t0\t0\n')
        self.assertEqual(row['status'], 'HELD')
        self.assertEqual(row['gpu_req'], '')
        self.assertEqual(row['nodelist'], '')
        self.assertEqual(row['start_time'], '')
        self.assertEqual(row['end_time'], '')
        self.assertEqual(row['walltime_used'], '')

    def test_undefined_never_reaches_a_column(self):
        row = self.job('zed\tundefined\tundefined\t4001\t0\t4\t0\tundefined\t2048\tundefined\t1\t'
                       'slot1@node301\t1705305600\t1705305912\t1705313430\t0\t1000\t10\t100\t'
                       '600\t10\t100\n')
        self.assertNotIn('undefined', row.values())
        self.assertEqual(row['group'], '')
        self.assertEqual(row['cpus_req'], '')
        self.assertEqual(row['nodelist'], 'node301')


if __name__ == '__main__':
    unittest.main()
