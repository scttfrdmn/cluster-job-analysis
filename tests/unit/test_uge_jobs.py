"""sjexport.uge_jobs: qacct parsing and PE node counts."""
import os
import unittest

from sjexport.uge_jobs import (
    FIELDNAMES,
    apply_qacct_field,
    estimate_nodes,
    fill_node_count,
    iter_qacct_records,
    job_output_row,
    parse_qacct_date,
    parse_qacct_records,
    split_qacct_line,
)

FIXTURES = os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', 'fixtures', 'uge')

PE_CONFIGS = {
    'smp': {'allocation_rule': '$pe_slots', 'slots_per_host': 'SMP'},
    'mpi': {'allocation_rule': '$fill_up', 'slots_per_host': 'fill_up'},
    'rr': {'allocation_rule': '$round_robin', 'slots_per_host': 'round_robin'},
    'fixed16': {'allocation_rule': '16', 'slots_per_host': '16'},
    'zero': {'allocation_rule': '0', 'slots_per_host': '0'},
}


def fields(*pairs):
    """Apply (key, value) pairs to a new record, in order, and return it."""
    record = {}
    for key, value in pairs:
        apply_qacct_field(record, key, value)
    return record


class ParseQacctDateTest(unittest.TestCase):
    def test_formats(self):
        self.assertEqual(parse_qacct_date('Mon Jan 15 08:00:00 2024'), '2024-01-15 08:00:00')
        self.assertEqual(parse_qacct_date('Mon Jan  1 08:11:00 2024'), '2024-01-01 08:11:00')
        self.assertEqual(parse_qacct_date('01/15/2024 08:01:00'), '2024-01-15 08:01:00')

    def test_not_a_date_is_blank(self):
        for value in ('', '-', 'garbage', 'Tue 2024-01-16'):
            self.assertEqual(parse_qacct_date(value), '', value)


class SplitQacctLineTest(unittest.TestCase):
    def test_key_and_value(self):
        self.assertEqual(split_qacct_line('qname        gpu.q'), ('qname', 'gpu.q'))
        self.assertEqual(split_qacct_line('start_time   Mon Jan  1 08:05:12 2024'),
                         ('start_time', 'Mon Jan  1 08:05:12 2024'))
        self.assertEqual(split_qacct_line('failed       100 : assumedly after job'),
                         ('failed', '100 : assumedly after job'))

    def test_a_single_space_after_a_long_key(self):
        # qacct pads keys to 13 characters: ru_wallclock (12) gets one space
        self.assertEqual(split_qacct_line('ru_wallclock 8118'), ('ru_wallclock', '8118'))
        self.assertEqual(split_qacct_line('qsub_time    Mon Jan 15 08:00:00 2024'),
                         ('qsub_time', 'Mon Jan 15 08:00:00 2024'))

    def test_not_a_field(self):
        for line in ('', '  indented   line', 'keyonly', '\tindented value'):
            self.assertIsNone(split_qacct_line(line), line)


class ApplyQacctFieldTest(unittest.TestCase):
    def test_names(self):
        record = fields(('qname', 'gpu.q'), ('hostname', 'node01'), ('group', 'physics'),
                        ('owner', 'alice'), ('jobname', 'train'))
        self.assertEqual(record, {'queue': 'gpu.q', 'nodelist': 'node01', 'group': 'physics',
                                  'user': 'alice', 'job_name': 'train'})

    def test_project_then_department(self):
        self.assertEqual(fields(('project', 'p'), ('department', 'd'))['account'], 'p')
        self.assertEqual(fields(('department', 'd'))['account'], 'd')
        self.assertEqual(fields(('department', 'd'), ('project', 'p'))['account'], 'p')

    def test_array_task_id_extends_job_id(self):
        record = fields(('jobnumber', '1003'), ('taskid', '1'))
        self.assertEqual(record['job_id'], '1003.1')
        self.assertEqual(record['job_number'], '1003')
        self.assertEqual(fields(('jobnumber', '1001'), ('taskid', 'undefined'))['job_id'], '1001')

    def test_slots_are_requested_and_allocated_cpus(self):
        self.assertEqual(fields(('slots', '16')),
                         {'slots': '16', 'cpus_req': '16', 'cpus_alloc': '16'})

    def test_parallel_environment(self):
        self.assertEqual(fields(('granted_pe', 'mpi')), {'pe_name': 'mpi', 'is_parallel': True})
        self.assertEqual(fields(('granted_pe', 'NONE')), {'no_pe': True})
        self.assertEqual(fields(('granted_pe', 'undefined')), {'no_pe': True})
        self.assertEqual(fields(('pe_taskid', '2')), {'pe_tasks': '2'})
        self.assertEqual(fields(('pe_taskid', 'undefined')), {})

    def test_memory_in_mb(self):
        self.assertEqual(fields(('maxvmem', '52.000G'))['maxvmem_mb'], '53248')
        self.assertEqual(fields(('maxvmem', '0.000'))['maxvmem_mb'], '')
        # ru_maxrss is in KB
        self.assertEqual(fields(('ru_maxrss', '1048576'))['ru_maxrss_mb'], '1024')

    def test_cpu_and_wallclock(self):
        record = fields(('cpu', '8134.224'), ('ru_wallclock', '600.7'))
        self.assertEqual(record, {'cpu_time_used': '8134.224', 'walltime_used': '600'})
        self.assertEqual(fields(('cpu', '12'))['cpu_time_used'], '12.0')
        self.assertEqual(fields(('wallclock', '77.9'))['walltime_used'], '77')
        self.assertEqual(fields(('cpu', 'n/a'), ('ru_wallclock', '')), {})

    def test_times_with_a_seconds_suffix(self):
        record = fields(('cpu', '8134.224s'), ('ru_wallclock', '8118.000s'))
        self.assertEqual(record, {'cpu_time_used': '8134.224', 'walltime_used': '8118'})

    def test_qsub_time_is_the_submit_time(self):
        self.assertEqual(fields(('qsub_time', 'Mon Jan 15 08:00:00 2024')),
                         {'submit_time': '2024-01-15 08:00:00'})

    def test_dates(self):
        record = fields(('submission_time', 'Mon Jan 15 08:00:00 2024'),
                        ('start_time', '01/15/2024 08:01:00'),
                        ('end_time', 'Mon Jan  1 08:11:00 2024'))
        self.assertEqual(record, {'submit_time': '2024-01-15 08:00:00',
                                  'start_time': '2024-01-15 08:01:00',
                                  'end_time': '2024-01-01 08:11:00'})

    def test_unreadable_date_keeps_earlier_value(self):
        record = fields(('end_time', 'Mon Jan 15 08:11:00 2024'), ('end_time', 'garbage'))
        self.assertEqual(record['end_time'], '2024-01-15 08:11:00')
        self.assertEqual(fields(('start_time', '-')), {})

    def test_exit_status_replaces_failed(self):
        self.assertEqual(fields(('failed', '0'))['exit_status'], '0')
        self.assertEqual(fields(('failed', '100 : assumedly after job'),
                                ('exit_status', '137'))['exit_status'], '137')

    def test_other_fields_are_ignored(self):
        self.assertEqual(fields(('ru_utime', '7934.223'), ('io', '1.5'), ('account', 'sge')), {})


QACCT = """\
ignored before the first separator
qname        nope.q
==============================================================
qname        gpu.q
hostname     gpu-node01
owner        alice
jobnumber    1001
taskid       undefined
granted_pe   smp
slots        16
maxvmem      52.000G
  indented     not a field
==============================================================
qname        b.q
jobname      no_job_number
==============================================================
ACCOUNTING SUMMARY
Total System Usage
jobnumber    1002
granted_pe   NONE
"""


class ParseQacctRecordsTest(unittest.TestCase):
    def test_one_record_per_job_number(self):
        records = parse_qacct_records(QACCT.splitlines(True))
        self.assertEqual(records, [
            {'queue': 'gpu.q', 'nodelist': 'gpu-node01', 'user': 'alice',
             'job_id': '1001', 'job_number': '1001', 'pe_name': 'smp', 'is_parallel': True,
             'slots': '16', 'cpus_req': '16', 'cpus_alloc': '16', 'maxvmem_mb': '53248'},
            {'job_id': '1002', 'job_number': '1002', 'no_pe': True},
        ])

    def test_empty_input(self):
        self.assertEqual(parse_qacct_records([]), [])
        records = iter_qacct_records(iter(QACCT.splitlines(True)))
        self.assertEqual(next(records)['job_number'], parse_qacct_records(QACCT.splitlines(True))[0]['job_number'])
        self.assertEqual(parse_qacct_records(['=' * 62 + '\n', '\n']), [])

    def test_fixture(self):
        with open(os.path.join(FIXTURES, 'qacct.txt')) as f:
            records = parse_qacct_records(f)
        self.assertEqual([r['job_id'] for r in records], ['1001', '1002', '1003.1'])
        self.assertEqual([r['pe_name'] for r in records], ['smp', 'smp', 'mpi'])
        self.assertEqual(records[1]['exit_status'], '1')
        self.assertEqual(records[0]['start_time'], '2024-01-15 08:05:12')
        self.assertEqual(records[0]['submit_time'], '2024-01-15 08:00:00')
        self.assertEqual([r['walltime_used'] for r in records], ['8118', '312', '5400'])


class EstimateNodesTest(unittest.TestCase):
    def test_24_cores_per_node(self):
        self.assertEqual(estimate_nodes(0), '1')
        self.assertEqual(estimate_nodes(1), '1')
        self.assertEqual(estimate_nodes(24), '1')
        self.assertEqual(estimate_nodes(25), '2')
        self.assertEqual(estimate_nodes(96), '4')


class FillNodeCountTest(unittest.TestCase):
    def nodes(self, rec, pe_configs=PE_CONFIGS):
        fill_node_count(rec, pe_configs)
        return rec.get('nodes', ''), rec.get('nodes_estimated', '')

    def pe_job(self, pe_name, slots):
        return fields(('granted_pe', pe_name), ('slots', slots))

    def test_job_without_pe_is_one_node(self):
        self.assertEqual(self.nodes(fields(('granted_pe', 'NONE'), ('slots', '4'))), ('1', ''))
        self.assertEqual(self.nodes(fields(('granted_pe', 'NONE'))), ('1', ''))

    def test_granted_pe_not_reported(self):
        self.assertEqual(self.nodes(fields(('slots', '4'))), ('', ''))

    def test_smp_pe_is_one_node(self):
        self.assertEqual(self.nodes(self.pe_job('smp', '30')), ('1', ''))

    def test_fixed_slots_per_host(self):
        self.assertEqual(self.nodes(self.pe_job('fixed16', '48')), ('3', ''))
        self.assertEqual(self.nodes(self.pe_job('fixed16', '17')), ('2', ''))
        self.assertEqual(self.nodes(self.pe_job('fixed16', '1')), ('1', ''))
        self.assertEqual(self.nodes(self.pe_job('fixed16', '0')), ('1', ''))

    def test_layout_decided_at_run_time_is_estimated(self):
        self.assertEqual(self.nodes(self.pe_job('mpi', '96')), ('', '4'))
        self.assertEqual(self.nodes(self.pe_job('rr', '25')), ('', '2'))
        self.assertEqual(self.nodes(self.pe_job('zero', '25')), ('', '2'))

    def test_pe_without_config_is_estimated(self):
        self.assertEqual(self.nodes(self.pe_job('unknownpe', '25')), ('', '2'))
        self.assertEqual(self.nodes(self.pe_job('smp', '8'), {}), ('', '1'))

    def test_slot_count_not_reported(self):
        self.assertEqual(self.nodes(fields(('granted_pe', 'mpi'))), ('', ''))
        self.assertEqual(self.nodes(self.pe_job('mpi', 'abc')), ('', ''))

    def test_known_node_count_is_kept(self):
        rec = self.pe_job('mpi', '96')
        rec['nodes'] = '7'
        self.assertEqual(self.nodes(rec), ('7', ''))


class JobOutputRowTest(unittest.TestCase):
    def test_every_column_and_nothing_else(self):
        rec = fields(('jobnumber', '1'), ('granted_pe', 'NONE'), ('maxvmem', '1.000G'))
        fill_node_count(rec, {})
        row = job_output_row(rec, 'uge', 'GE 8.6')
        self.assertEqual(list(row), FIELDNAMES)
        self.assertEqual(row['scheduler'], 'uge')
        self.assertEqual(row['scheduler_version'], 'GE 8.6')
        self.assertEqual(row['job_id'], '1')
        self.assertEqual(row['nodes'], '1')
        self.assertEqual(row['mem_used'], '1024')

    def test_mem_used_from_maxvmem_then_ru_maxrss(self):
        both = fields(('maxvmem', '1.000G'), ('ru_maxrss', '2048'))
        self.assertEqual(job_output_row(both, 'uge', 'x')['mem_used'], '1024')
        no_vmem = fields(('maxvmem', '0.000'), ('ru_maxrss', '2048'))
        self.assertEqual(job_output_row(no_vmem, 'uge', 'x')['mem_used'], '2')
        self.assertEqual(job_output_row({}, 'uge', 'x')['mem_used'], '')

    def test_missing_values_stay_blank(self):
        row = job_output_row({'job_id': '1'}, 'uge', 'x')
        for column in ('group', 'cpus_req', 'mem_req', 'nodes', 'submit_time',
                       'walltime_used', 'nodes_estimated'):
            self.assertEqual(row[column], '', column)


if __name__ == '__main__':
    unittest.main()
