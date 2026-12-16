"""sjexport.slurm_jobs: sacct --parsable2 parsing."""
import os
import unittest
from datetime import datetime

from sjexport import slurm_jobs as sj

HEADER = ['JobID', 'JobIDRaw', 'JobName', 'State', 'Start', 'Submit',
          'MaxRSS', 'TRESUsageInTot', 'TotalCPU', 'Elapsed', 'TRESUsageInMax']


def line(**values):
    return '|'.join(values.get(name, '') for name in HEADER) + '\n'


class DurationTest(unittest.TestCase):
    def test_every_sacct_form(self):
        cases = {
            '00:00.012': '0.012',
            '38:12.417': '2292.417',
            '02:14:22': '8062.0',
            '1-02:30:00': '95400.0',
            '1-00:00': '86400.0',      # D-MM:SS is read as minutes and seconds
            '00:00:00': '0.0',
        }
        for value, seconds in cases.items():
            self.assertEqual(sj.parse_slurm_duration(value), seconds, value)

    def test_no_value_markers_are_blank(self):
        for value in ('', None, 'INVALID', 'Unknown', 'N/A', 'None', '  '):
            self.assertEqual(sj.parse_slurm_duration(value), '', value)

    def test_unreadable_values_are_none(self):
        for value in ('abc', '12', '1-2-3', '::'):
            self.assertIsNone(sj.parse_slurm_duration(value), value)

    def test_parse_duration_field_collects_unreadable_values(self):
        unparsed = {'TotalCPU': []}
        self.assertEqual(sj.parse_duration_field({'TotalCPU': 'garbage'}, 'TotalCPU', unparsed), '')
        self.assertEqual(unparsed['TotalCPU'], ['garbage'])
        self.assertEqual(sj.parse_duration_field({'TotalCPU': '01:00'}, 'TotalCPU', unparsed), '60.0')


class MemoryTest(unittest.TestCase):
    def test_suffixes(self):
        self.assertEqual(sj.parse_mem_mb('2048K'), 2.0)
        self.assertEqual(sj.parse_mem_mb('9M'), 9.0)
        self.assertEqual(sj.parse_mem_mb('1.5G'), 1536.0)
        self.assertEqual(sj.parse_mem_mb('1T'), 1024.0 ** 2)
        self.assertEqual(sj.parse_mem_mb('1048576'), 1.0)

    def test_blank_and_unreadable(self):
        for value in ('', None, 'xyzM', 'G'):
            self.assertIsNone(sj.parse_mem_mb(value), value)

    def test_format_mb(self):
        self.assertEqual(sj.format_mb(None), '')
        self.assertEqual(sj.format_mb(1535.9), '1535')
        self.assertEqual(sj.format_mb(0.0), '0')

    def test_split_req_mem(self):
        self.assertEqual(sj.split_req_mem('64Gn', False), ('64G', 'per_node'))
        self.assertEqual(sj.split_req_mem('2Gc', True), ('2G', 'per_cpu'))
        self.assertEqual(sj.split_req_mem('64G', True), ('64G', 'job'))
        self.assertEqual(sj.split_req_mem('64G', False), ('64G', ''))
        self.assertEqual(sj.split_req_mem('', True), ('', ''))


class TresTest(unittest.TestCase):
    def test_tres_value(self):
        tres = 'cpu=4,mem=12G,energy=0,gres/gpu=2'
        self.assertEqual(sj.tres_value(tres, 'mem'), '12G')
        self.assertEqual(sj.tres_value(tres, 'gres/gpu'), '2')
        self.assertEqual(sj.tres_value(tres, 'node'), '')
        self.assertEqual(sj.tres_value('', 'mem'), '')

    def test_gpu_count_and_types(self):
        self.assertEqual(sj.parse_tres_allocation('cpu=16,gres/gpu=2,gres/gpu:v100=2'), ('2', 'v100:2'))
        self.assertEqual(
            sj.parse_tres_allocation('cpu=16,gres/gpu=4,gres/gpu:v100=2,gres/gpu:a100=2'),
            ('4', 'a100:2,v100:2'))
        self.assertEqual(
            sj.parse_tres_allocation('gres/gpu=3,gres/gpu:a100=1,gres/gpu:h100=2'),
            ('3', 'h100:2,a100:1'))
        self.assertEqual(sj.parse_tres_allocation('cpu=16,mem=32G'), ('', ''))
        self.assertEqual(sj.parse_tres_allocation(''), ('', ''))
        self.assertEqual(sj.parse_tres_allocation(None), ('', ''))

    def test_zero_and_odd_gpu_values(self):
        self.assertEqual(sj.parse_tres_allocation('gres/gpu=0,gres/gpu:a100=0'), ('0', ''))
        self.assertEqual(sj.parse_tres_allocation('gres/gpu=two,gres/gpu'), ('', ''))


class NodeTypeTest(unittest.TestCase):
    def test_gpus_win(self):
        self.assertEqual(sj.detect_node_type('2', 'highmem', ''), 'gpu')

    def test_partition_then_qos(self):
        self.assertEqual(sj.detect_node_type('', 'gpu-short', ''), 'gpu')
        self.assertEqual(sj.detect_node_type('0', 'high-mem', ''), 'highmem')
        self.assertEqual(sj.detect_node_type('', 'BigMem', ''), 'largemem')
        self.assertEqual(sj.detect_node_type('', 'general', 'gpu_qos'), 'gpu')
        self.assertEqual(sj.detect_node_type('', 'general', 'normal'), 'compute')
        self.assertEqual(sj.detect_node_type('', None, None), 'compute')


class SmallHelpersTest(unittest.TestCase):
    def test_walltime_req_seconds(self):
        self.assertEqual(sj.walltime_req_seconds('90'), '5400')
        for value in ('UNLIMITED', 'Partition_Limit', '', None, '1.5'):
            self.assertEqual(sj.walltime_req_seconds(value), '', value)

    def test_blank_if(self):
        self.assertEqual(sj.blank_if(' Unknown ', sj.TIME_BLANKS), '')
        self.assertEqual(sj.blank_if('2024-01-15T08:00:00', sj.TIME_BLANKS), '2024-01-15T08:00:00')
        self.assertEqual(sj.blank_if(None, sj.TIME_BLANKS), '')

    def test_slurm_version_at_least(self):
        self.assertTrue(sj.slurm_version_at_least('slurm 21.08.8', 21, 8))
        self.assertTrue(sj.slurm_version_at_least('23.02.1', 21, 8))
        self.assertFalse(sj.slurm_version_at_least('20.11.9', 21, 8))
        self.assertFalse(sj.slurm_version_at_least('unknown', 21, 8))
        self.assertFalse(sj.slurm_version_at_least(None, 21, 8))

    def test_parse_time(self):
        self.assertEqual(sj.parse_time('2024-01-15T08:00:00'), datetime(2024, 1, 15, 8, 0, 0))
        for value in ('Unknown', '', None, '2024-01-15 08:00:00'):
            self.assertIsNone(sj.parse_time(value), value)


class RunawayTest(unittest.TestCase):
    SNAPSHOT = {('101', '2024-01-15T07:00:00')}
    JUDGE_BEFORE = datetime(2024, 1, 15, 11, 55, 0)

    def flag(self, **row):
        return sj.runaway_flag(row, self.SNAPSHOT, self.JUDGE_BEFORE)

    def test_no_snapshot_means_not_checked(self):
        self.assertEqual(sj.runaway_flag({'State': 'RUNNING'}, None, None), '')

    def test_running_and_in_squeue_is_not_runaway(self):
        self.assertEqual(self.flag(State='RUNNING', JobIDRaw='101', Submit='2024-01-15T07:00:00',
                                   Start='2024-01-15T08:00:00'), 'no')

    def test_running_but_missing_from_squeue_is_runaway(self):
        self.assertEqual(self.flag(State='RUNNING', JobIDRaw='102', Submit='2024-01-15T07:00:00',
                                   Start='2024-01-15T08:00:00'), 'yes')

    def test_a_reused_job_id_is_matched_on_submit_time_too(self):
        self.assertEqual(self.flag(State='RUNNING', JobIDRaw='101', Submit='2023-06-01T00:00:00',
                                   Start='2024-01-15T08:00:00'), 'yes')

    def test_jobs_started_near_the_snapshot_are_not_judged(self):
        self.assertEqual(self.flag(State='RUNNING', JobIDRaw='102', Submit='2024-01-15T11:58:00',
                                   Start='2024-01-15T11:58:30'), '')
        self.assertEqual(self.flag(State='RUNNING', JobIDRaw='102', Start='Unknown'), '')

    def test_finished_jobs_are_not_runaway(self):
        self.assertEqual(self.flag(State='COMPLETED', JobIDRaw='102'), 'no')

    def test_read_snapshot_keys(self):
        keys = sj.read_snapshot_keys(['101|2024-01-15T07:00:00\n', ' 102 | x \n', '\n', '|orphan\n'])
        self.assertEqual(keys, {('101', '2024-01-15T07:00:00'), ('102', 'x')})


class StepMergeTest(unittest.TestCase):
    def jobs(self, lines):
        stats = sj.new_context()['stats']
        return list(sj.iter_jobs(lines, HEADER, stats)), stats

    def test_steps_merge_into_their_job(self):
        jobs, stats = self.jobs([
            line(JobID='100', JobName='train'),
            line(JobID='100.batch', MaxRSS='2048K', TRESUsageInTot='cpu=1,mem=4M'),
            line(JobID='100.extern', MaxRSS='1024K'),
            line(JobID='100.0', MaxRSS='6M', TRESUsageInTot='mem=12M'),
            line(JobID='101'),
        ])
        self.assertEqual([j['row']['JobID'] for j in jobs], ['100', '101'])
        self.assertEqual(jobs[0]['max_rss'], 6.0)
        self.assertEqual(jobs[0]['mem_total'], 12.0)
        self.assertIsNone(jobs[1]['max_rss'])
        self.assertEqual(stats['orphan_steps'], 0)

    def test_gpu_usage_is_the_largest_step_peak(self):
        jobs, _stats = self.jobs([
            line(JobID='100'),
            line(JobID='100.batch', TRESUsageInMax='cpu=1,gres/gpumem=493120K,gres/gpuutil=3,mem=2M'),
            line(JobID='100.0', TRESUsageInMax='gres/gpumem=151914335436,gres/gpuutil=388'),
            line(JobID='100.extern', TRESUsageInMax='gres/gpumem=0,gres/gpuutil=0'),
            line(JobID='101'),
            line(JobID='101.batch', TRESUsageInMax='cpu=1,mem=2M'),
            line(JobID='102'),
            line(JobID='102.batch', TRESUsageInMax='gres/gpumem=0,gres/gpuutil=0'),
        ])
        self.assertEqual(jobs[0]['gpu_util'], 388.0)
        self.assertAlmostEqual(jobs[0]['gpu_mem'], 151914335436 / 1048576)
        # Not recorded: blank. Recorded as 0: 0.
        self.assertIsNone(jobs[1]['gpu_util'])
        self.assertIsNone(jobs[1]['gpu_mem'])
        self.assertEqual((jobs[2]['gpu_util'], jobs[2]['gpu_mem']), (0.0, 0.0))

    def test_unreadable_gpu_values_are_skipped(self):
        jobs, _stats = self.jobs([
            line(JobID='100'),
            line(JobID='100.batch', TRESUsageInMax='gres/gpumem=lots,gres/gpuutil=-1'),
        ])
        self.assertIsNone(jobs[0]['gpu_util'])
        self.assertIsNone(jobs[0]['gpu_mem'])

    def test_array_and_het_job_steps(self):
        jobs, _stats = self.jobs([
            line(JobID='123_4'), line(JobID='123_4.batch', MaxRSS='3M'),
            line(JobID='123+0'), line(JobID='123+0.batch', MaxRSS='5M'),
        ])
        self.assertEqual([j['max_rss'] for j in jobs], [3.0, 5.0])

    def test_orphan_steps_are_counted_and_skipped(self):
        jobs, stats = self.jobs([line(JobID='99.batch', MaxRSS='1M'), line(JobID='100'),
                                 line(JobID='98.0', MaxRSS='9M')])
        self.assertEqual(len(jobs), 1)
        self.assertIsNone(jobs[0]['max_rss'])
        self.assertEqual(stats['orphan_steps'], 2)

    def test_a_pipe_in_the_job_name_is_rejoined(self):
        jobs, stats = self.jobs([line(JobID='100', JobName='a|b', State='RUNNING')])
        self.assertEqual(jobs[0]['row']['JobName'], 'a|b')
        self.assertEqual(jobs[0]['row']['State'], 'RUNNING')
        self.assertEqual(stats['rejoined'], 1)

    def test_short_rows_and_blank_lines_are_skipped(self):
        jobs, stats = self.jobs(['100|x\n', '\n', '   \n', line(JobID='101')])
        self.assertEqual([j['row']['JobID'] for j in jobs], ['101'])
        self.assertEqual(stats['malformed'], 1)

    def test_extra_fields_without_a_job_name_column_are_malformed(self):
        stats = sj.new_context()['stats']
        rows = list(sj.iter_jobs(['1|2|3\n'], ['JobID', 'State'], stats))
        self.assertEqual(rows, [])
        self.assertEqual(stats['malformed'], 1)

    def test_empty_input(self):
        jobs, _stats = self.jobs([])
        self.assertEqual(jobs, [])


class BuildRecordTest(unittest.TestCase):
    def test_record_from_a_job_and_its_steps(self):
        ctx = sj.new_context('slurm', '23.02.1')
        job = {'row': {'JobID': '100', 'User': 'u1', 'ReqMem': '64G', 'TotalCPU': '01:00',
                       'Elapsed': 'INVALID', 'AllocTRES': 'gres/gpu=1,gres/gpu:a100=1',
                       'Partition': 'general', 'TimelimitRaw': '60', 'Reason': 'None',
                       'Eligible': 'Unknown', 'State': 'COMPLETED'},
               'max_rss': 1536.4, 'mem_total': None}
        rec = sj.build_record(job, ctx)
        self.assertEqual(rec['scheduler_version'], '23.02.1')
        self.assertEqual((rec['mem_req'], rec['mem_req_basis']), ('64G', 'job'))
        self.assertEqual(rec['cpu_time_used'], '60.0')
        self.assertEqual(rec['walltime_used'], '')
        self.assertEqual((rec['gpu_count'], rec['gpu_types'], rec['node_type']), ('1', 'a100:1', 'gpu'))
        self.assertEqual((rec['mem_used'], rec['mem_used_total']), ('1536', ''))
        self.assertEqual(rec['walltime_req'], '3600')
        self.assertEqual((rec['wait_reason'], rec['eligible_time'], rec['runaway']), ('', '', ''))
        # Nothing the scheduler didn't report is filled in (#25)
        self.assertEqual((rec['group'], rec['nodes'], rec['cpus_req']), ('', '', ''))

    def test_runaway_jobs_add_core_hours(self):
        ctx = sj.new_context('slurm', '23.02', set(), datetime(2024, 1, 16))
        job = {'row': {'JobID': '1', 'State': 'RUNNING', 'Start': '2024-01-15T00:00:00',
                       'AllocCPUS': '8', 'Elapsed': '02:00:00'},
               'max_rss': None, 'mem_total': None}
        self.assertEqual(sj.build_record(job, ctx)['runaway'], 'yes')
        self.assertEqual(ctx['stats']['runaway_jobs'], 1)
        self.assertAlmostEqual(ctx['stats']['runaway_core_hours'], 16.0)

    def test_old_slurm_req_mem_without_suffix_has_no_basis(self):
        ctx = sj.new_context('slurm', '20.11.9')
        rec = sj.build_record({'row': {'ReqMem': '4000M'}, 'max_rss': None, 'mem_total': None}, ctx)
        self.assertEqual((rec['mem_req'], rec['mem_req_basis']), ('4000M', ''))



class GpuUsageFixtureTest(unittest.TestCase):
    """tests/fixtures/slurm/sacct_gpu_usage.txt, through the whole parser (#24)."""

    def test_fixture(self):
        path = os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', 'fixtures', 'slurm',
                            'sacct_gpu_usage.txt')
        with open(path) as fh:
            header = fh.readline().rstrip('\n').split('|')
            ctx = sj.new_context()
            records = {r['job_id']: r for r in
                       (sj.build_record(job, ctx) for job in sj.iter_jobs(fh, header, ctx['stats']))}
        got = {k: (r['gpu_count'], r['gpu_util_max'], r['gpu_mem_max_mb']) for k, r in records.items()}
        self.assertEqual(got, {
            '5001': ('1', '100', '38888'),     # the published step line
            '5002': ('4', '388', '144876'),    # summed over 4 GPUs; bare bytes
            '5003': ('1', '', ''),             # GPU job, no usage keys
            '5004': ('1', '0', '0'),           # idle: Slurm recorded 0
            '5005': ('', '', ''),              # CPU only
        })


class FormatNumberTest(unittest.TestCase):
    def test_format_number(self):
        self.assertEqual(sj.format_number(None), '')
        self.assertEqual(sj.format_number(100.0), '100')
        self.assertEqual(sj.format_number(12.345), '12.35')
        self.assertEqual(sj.format_number(0.0), '0')


if __name__ == '__main__':
    unittest.main()
