"""sjexport.pbs_jobs: PBS accounting log parsing."""
import unittest

from utc import setUpModule, tearDownModule  # noqa: F401

from sjexport.pbs_jobs import (
    FIELDNAMES,
    end_record_to_row,
    epoch_to_iso,
    hms_to_seconds,
    parse_end_record,
    parse_exec_host,
    parse_torque_nodes,
    pbs_mem_mb,
)

# 2024-01-15 08:00:00 UTC
CTIME = '1705305600'


def row(attrs, timestamp=CTIME):
    return end_record_to_row(timestamp, '1001.pbs', attrs, 'pbs', 'PBS Pro 2022.1')


class ParseEndRecordTest(unittest.TestCase):
    def test_end_record(self):
        line = '01/15/2024 09:35:12;E;1001.pbs;user=alice;queue=workq;Exit_status=0\n'
        self.assertEqual(parse_end_record(line),
                         ('01/15/2024 09:35:12', '1001.pbs',
                          {'user': 'alice', 'queue': 'workq', 'Exit_status': '0'}))

    def test_value_keeps_later_equals_signs(self):
        _, _, attrs = parse_end_record('t;E;1;Resource_List.select=1:ncpus=4:mem=2gb')
        self.assertEqual(attrs, {'Resource_List.select': '1:ncpus=4:mem=2gb'})

    def test_fields_without_equals_are_skipped(self):
        self.assertEqual(parse_end_record('t;E;1;noequals;user=a'), ('t', '1', {'user': 'a'}))

    def test_other_record_types(self):
        for record_type in ('Q', 'S', 'D', 'A', 'e'):
            self.assertIsNone(parse_end_record(f't;{record_type};1;user=a'), record_type)

    def test_not_a_record(self):
        for line in ('', '\n', '   ', '# comment;E;1;user=a', 'malformed;line',
                     '01/17/2024 10:00:00;E;3007.pbs'):
            self.assertIsNone(parse_end_record(line), line)


class EpochToIsoTest(unittest.TestCase):
    def test_epoch_seconds(self):
        self.assertEqual(epoch_to_iso(CTIME), '2024-01-15 08:00:00')

    def test_unreadable_is_blank(self):
        for value in ('', 'bad', '1705305600.5', '01/15/2024 09:35:12', '9' * 20):
            self.assertEqual(epoch_to_iso(value), '', value)


class PbsMemMbTest(unittest.TestCase):
    def test_units(self):
        self.assertEqual(pbs_mem_mb('8gb', 'mb'), '8192')
        self.assertEqual(pbs_mem_mb('16GB', 'mb'), '16384')
        self.assertEqual(pbs_mem_mb('8192mb', 'mb'), '8192')
        self.assertEqual(pbs_mem_mb('8388608kb', 'mb'), '8192')
        self.assertEqual(pbs_mem_mb('1023kb', 'mb'), '0')

    def test_default_unit(self):
        self.assertEqual(pbs_mem_mb('8192', 'mb'), '8192')
        self.assertEqual(pbs_mem_mb('4096', 'kb'), '4')
        self.assertEqual(pbs_mem_mb('2', 'gb'), '2048')

    def test_no_number_is_blank(self):
        for value in ('', 'gb', 'lots'):
            self.assertEqual(pbs_mem_mb(value, 'mb'), '', value)


class HmsToSecondsTest(unittest.TestCase):
    def test_hh_mm_ss(self):
        self.assertEqual(hms_to_seconds('02:28:32'), '8912')
        self.assertEqual(hms_to_seconds('00:00:00'), '0')
        self.assertEqual(hms_to_seconds('100:00:00'), '360000')

    def test_unreadable_is_blank(self):
        for value in ('', '1:2', '01:00:xx', '1:2:3:4', '5400'):
            self.assertEqual(hms_to_seconds(value), '', value)


class ParseTorqueNodesTest(unittest.TestCase):
    def test_nodes_and_ppn(self):
        self.assertEqual(parse_torque_nodes('2:ppn=16'), ('2', '32'))
        self.assertEqual(parse_torque_nodes('1:ppn=4:mem=8gb'), ('1', '4'))

    def test_nodes_only(self):
        self.assertEqual(parse_torque_nodes('3'), ('3', ''))

    def test_named_host_gives_ppn_only(self):
        self.assertEqual(parse_torque_nodes('node07:ppn=4'), ('', '4'))

    def test_nothing_readable(self):
        self.assertEqual(parse_torque_nodes(''), ('', ''))
        self.assertEqual(parse_torque_nodes('node07'), ('', ''))


class ParseExecHostTest(unittest.TestCase):
    def test_pbs_pro_multipliers(self):
        hosts, cpus = parse_exec_host('node1/0*2+node2/0*4')
        self.assertEqual(sorted(hosts), ['node1', 'node2'])
        self.assertEqual(cpus, 6)

    def test_one_cpu_per_entry_without_multiplier(self):
        hosts, cpus = parse_exec_host('n1/0+n1/1+n2/0')
        self.assertEqual(sorted(hosts), ['n1', 'n2'])
        self.assertEqual(cpus, 3)


class EndRecordToRowTest(unittest.TestCase):
    def test_pbs_pro_record(self):
        record = row({
            'user': 'alice', 'group': 'physics', 'account': 'acct_a', 'jobname': 'prep',
            'queue': 'workq', 'ctime': CTIME, 'start': '1705305912', 'Exit_status': '0',
            'Resource_List.ncpus': '8', 'Resource_List.mem': '16gb',
            'Resource_List.nodect': '2', 'exec_host': 'n1/0*4+n2/0*4',
            'resources_used.mem': '98304kb', 'resources_used.cput': '02:28:32',
            'resources_used.walltime': '01:30:00',
        })
        self.assertEqual(list(record), FIELDNAMES)
        self.assertEqual(record, {
            'scheduler': 'pbs', 'scheduler_version': 'PBS Pro 2022.1',
            'user': 'alice', 'group': 'physics', 'account': 'acct_a', 'job_id': '1001.pbs',
            'job_name': 'prep', 'queue': 'workq', 'cpus_req': '8', 'mem_req': '16384',
            'nodes': '2', 'nodelist': record['nodelist'],
            'submit_time': '2024-01-15 08:00:00', 'start_time': '2024-01-15 08:05:12',
            'end_time': '2024-01-15 08:00:00', 'exit_status': '0',
            'mem_used': '96', 'cpu_time_used': '8912', 'walltime_used': '5400',
            'cpus_alloc': '8',
        })
        self.assertEqual(sorted(record['nodelist'].split(',')), ['n1', 'n2'])

    def test_torque_node_spec(self):
        record = row({'Resource_List.nodes': '2:ppn=8', 'exec_host': 'n1/0+n1/1+n2/0'})
        self.assertEqual(record['nodes'], '2')
        self.assertEqual(record['cpus_req'], '16')
        self.assertEqual(record['cpus_alloc'], '3')

    def test_nodect_replaces_torque_node_count(self):
        record = row({'Resource_List.nodes': '3', 'Resource_List.nodect': '5'})
        self.assertEqual(record['nodes'], '5')

    def test_ncpus_comes_before_torque_spec(self):
        record = row({'Resource_List.ncpus': '12', 'Resource_List.nodes': '4:ppn=2'})
        self.assertEqual(record['cpus_req'], '12')

    def test_exec_host_counts_nodes_when_not_requested(self):
        record = row({'exec_host': 'n3/0+n4/0'})
        self.assertEqual(record['nodes'], '2')
        self.assertEqual(sorted(record['nodelist'].split(',')), ['n3', 'n4'])

    def test_account_falls_back_to_account_name(self):
        self.assertEqual(row({'Account_Name': 'grant1'})['account'], 'grant1')
        self.assertEqual(row({'account': 'a', 'Account_Name': 'b'})['account'], 'a')

    def test_memory_without_unit(self):
        # Requests default to MB, usage to KB
        record = row({'Resource_List.mem': '8192', 'resources_used.mem': '4096'})
        self.assertEqual(record['mem_req'], '8192')
        self.assertEqual(record['mem_used'], '4')

    def test_unreadable_values_are_blank(self):
        record = row({'ctime': 'bad', 'start': '', 'resources_used.cput': '1:2',
                      'resources_used.walltime': '01:00:xx', 'Resource_List.mem': 'lots'},
                     timestamp='not a time')
        for column in ('submit_time', 'start_time', 'end_time', 'cpu_time_used',
                       'walltime_used', 'mem_req'):
            self.assertEqual(record[column], '', column)

    def test_missing_values_stay_blank(self):
        record = row({})
        self.assertEqual(record['job_id'], '1001.pbs')
        for column in FIELDNAMES[2:]:
            if column not in ('job_id', 'end_time'):
                self.assertEqual(record[column], '', column)


if __name__ == '__main__':
    unittest.main()
