"""sjexport.su: service units from a job export."""
import csv
import io
import json
import os
import stat
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout

from sjexport.su import (
    SUError,
    check_formula,
    default_config,
    describe,
    evaluate,
    fmt,
    job_su,
    job_values,
    job_weight,
    load_config,
    main,
    period_of,
    report,
)

JOB = {'user': 'alice', 'account': 'proj_a', 'partition': 'gpu', 'node_type': 'gpu',
       'cpus_alloc': '16', 'cpus_req': '8', 'walltime_used': '7200', 'cpu_time_used': '36000',
       'mem_used': '2048', 'gpu_count': '2', 'nodes': '1', 'end_time': '2024-01-15T10:20:30'}


class TempDirTestCase(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)

    def path(self, name):
        return os.path.join(self.tmp.name, name)

    def write(self, name, text):
        with open(self.path(name), 'w', encoding='utf-8', newline='') as fh:
            fh.write(text)
        return self.path(name)

    def config(self, text):
        return load_config(self.write('su.ini', text))


class FormulaTest(unittest.TestCase):
    def run_formula(self, text, **values):
        return evaluate(check_formula(text), values)

    def test_arithmetic(self):
        self.assertEqual(self.run_formula('cpus * walltime_hours + 4 * gpu_hours',
                                          cpus=16.0, walltime_hours=2.0, gpu_hours=4.0), 48.0)
        self.assertEqual(self.run_formula('-(cpus // 3) % 4 + +1', cpus=10.0), 2.0)
        self.assertEqual(self.run_formula('max(core_hours, cpu_hours, 1)', core_hours=2.0,
                                          cpu_hours=3.0), 3.0)
        self.assertEqual(self.run_formula('abs(min(cpus, -5))', cpus=1.0), 5.0)
        self.assertEqual(self.run_formula('1.5e2'), 150.0)

    def test_blank_variable_gives_none(self):
        self.assertIsNone(self.run_formula('cpus * walltime_hours', cpus=None, walltime_hours=2.0))
        self.assertIsNone(self.run_formula('max(cpus, 1)', cpus=None))

    def test_refused(self):
        for text in ('__import__("os").system("id")', 'open("/etc/passwd")', 'cpus ** 2',
                     'cpus if gpus else 1', 'cpus < 2', '[cpus]', 'lambda: 1', 'cpus.real',
                     'max(*[1, 2])', 'max(cpus, key=abs)', 'max(cpus)', 'abs(cpus, 1)', 'min()',
                     '"text"', 'True', 'cpus and gpus', 'x', 'cpus; 1', 'cpus = 1', '',
                     '   ', 'f"{cpus}"', 'cpus @ cpus', 'cpus << 2', '~cpus', 'not cpus',
                     '1' * 501):
            with self.subTest(text=text[:40]):
                with self.assertRaises(SUError):
                    check_formula(text)

    def test_unknown_name_is_named(self):
        with self.assertRaisesRegex(SUError, "unknown name 'walltime'"):
            check_formula('cpus * walltime')


class ConfigTest(TempDirTestCase):
    def test_default(self):
        config = load_config(None)
        self.assertEqual(config['model'], 'core_hours')
        self.assertEqual(config['default_weight'], 1.0)
        self.assertEqual(describe(config), 'SU = core_hours x weight (default 1)')

    def test_full(self):
        config = self.config('[model]\ntype = Normalized  ; comment\n'
                             '[weights]\ndefault = 0.5\nGPU = 10  # comment\n'
                             '[normalized]\ncpu_factor = 1\nmemory_factor = 0.25\ngpu_factor = 3\n')
        self.assertEqual(config['model'], 'normalized')
        self.assertEqual(config['weights'], {'gpu': 10.0})
        self.assertEqual(config['default_weight'], 0.5)
        self.assertEqual(config['factors'], {'cpu_factor': 1.0, 'memory_factor': 0.25,
                                             'gpu_factor': 3.0})
        self.assertIn('normalized: (1 x core_hours + 0.25 x mem_gb_hours + 3 x gpu_hours)',
                      describe(config))

    def test_custom(self):
        config = self.config('[model]\ntype = custom\n[custom]\nformula = core_hours + 4 * gpu_hours\n')
        self.assertEqual(describe(config), 'SU = custom: core_hours + 4 * gpu_hours x weight (default 1)')

    def test_errors(self):
        for text in ('[model]\ntype = magic\n', '[weights]\ngpu = lots\n', '[weights]\ngpu = -1\n',
                     '[weights]\ngpu = nan\n', '[weights]\ngpu = inf\n', '[other]\nx = 1\n',
                     '[normalized]\ndisk_factor = 1\n', '[model]\ntype = custom\n',
                     '[model]\ntype = custom\n[custom]\nformula = cpus ** 2\n', 'no section\n',
                     '[weights]\ngpu = 1\ngpu = 2\n'):
            with self.subTest(text=text):
                with self.assertRaises(SUError):
                    self.config(text)

    def test_percent_is_not_interpolation(self):
        config = self.config('[model]\ntype = custom\n[custom]\nformula = cpus % 4\n')
        self.assertEqual(evaluate(config['formula'], {'cpus': 10.0}), 2.0)


class JobTest(unittest.TestCase):
    def test_values(self):
        values = job_values(JOB, True)
        self.assertEqual(values['cpus'], 16.0)  # cpus_alloc before cpus_req
        self.assertEqual(values['core_hours'], 32.0)
        self.assertEqual(values['cpu_hours'], 10.0)
        self.assertEqual(values['gpu_hours'], 4.0)
        self.assertEqual(values['mem_gb_hours'], 4.0)

    def test_cpu_column_order(self):
        for job, cpus in (({'cpus_req': '8', 'slots': '4'}, 8.0), ({'cpus': '', 'slots': '4'}, 4.0),
                          ({'cpus_alloc': 'x', 'cpus_req': '2'}, 2.0), ({}, None)):
            self.assertEqual(job_values(job, False)['cpus'], cpus)

    def test_gpus(self):
        self.assertEqual(job_values({'gpu_req': '3'}, True)['gpus'], 3.0)
        # The export reports GPUs and this job has none
        self.assertEqual(job_values({'gpu_count': ''}, True)['gpus'], 0.0)
        # The export doesn't report GPUs at all
        self.assertIsNone(job_values({}, False)['gpus'])

    def test_missing_values_stay_blank(self):
        values = job_values({'cpus_req': '4', 'walltime_used': '', 'mem_used': '-1'}, False)
        self.assertIsNone(values['core_hours'])
        self.assertIsNone(values['mem_gb_hours'])
        self.assertIsNone(values['cpu_hours'])

    def test_weight(self):
        config = default_config()
        config['weights'] = {'gpu': 10.0, 'bigmem': 2.0, 'compute': 0.5}
        self.assertEqual(job_weight({'partition': 'GPU'}, config), 10.0)
        self.assertEqual(job_weight({'partition': 'other', 'queue': 'bigmem'}, config), 2.0)
        self.assertEqual(job_weight({'partition': 'debug', 'node_type': 'compute'}, config), 0.5)
        self.assertEqual(job_weight({'partition': 'x,bigmem'}, config), 2.0)  # pending: a list
        self.assertEqual(job_weight({'partition': 'x'}, config), 1.0)

    def test_models(self):
        config = default_config()
        config['weights'] = {'gpu': 2.0}
        self.assertEqual(job_su(JOB, config, True)['su'], 64.0)
        config['model'] = 'cpu_hours'
        self.assertEqual(job_su(JOB, config, True)['su'], 20.0)
        config['model'] = 'normalized'
        config['factors'] = {'cpu_factor': 1.0, 'memory_factor': 0.5, 'gpu_factor': 10.0}
        self.assertEqual(job_su(JOB, config, True)['su'], (32 + 2 + 40) * 2.0)
        config['model'] = 'custom'
        config['formula'] = check_formula('core_hours / (gpus - 2)')  # divides by zero
        self.assertIsNone(job_su(JOB, config, True)['su'])

    def test_normalized_skips_zero_factors(self):
        config = default_config()
        config['model'] = 'normalized'  # memory and gpu factors 0: mem_used not needed
        self.assertEqual(job_su({'cpus': '2', 'walltime_used': '3600'}, config, False)['su'], 2.0)

    def test_fmt(self):
        self.assertEqual(fmt(None), '')
        self.assertEqual(fmt(2.0), '2')
        self.assertEqual(fmt(1 / 3), '0.3333')
        self.assertEqual(fmt(0.00001), '0')
        self.assertEqual(fmt(-0.00001), '0')


class PeriodTest(unittest.TestCase):
    def test_periods(self):
        job = {'end_time': '2024-01-01 10:00:00'}
        self.assertEqual(period_of(job, 'day'), '2024-01-01')
        self.assertEqual(period_of(job, 'month'), '2024-01')
        self.assertEqual(period_of(job, 'week'), '2024-W01')
        self.assertEqual(period_of({'end_time': '2024-12-30T01:00:00'}, 'week'), '2025-W01')
        for value in ('', 'Unknown', '2024-13-45 00:00:00'):
            self.assertEqual(period_of({'end_time': value}, 'week'), '')


class ReportCase(TempDirTestCase):
    HEADER = 'user,account,partition,cpus_alloc,walltime_used,cpu_time_used,mem_used,end_time\n'

    def jobs(self, *rows, name='jobs.csv'):
        return self.write(name, self.HEADER + ''.join(r + '\n' for r in rows))

    def read(self, path):
        with open(path, newline='', encoding='utf-8') as fh:
            return list(csv.reader(fh))

class ReportTest(ReportCase):
    def test_report(self):
        path = self.jobs('alice,a1,gpu,4,3600,7200,1024,2024-01-15T10:00:00',
                         'alice,a2,cpu,2,1800,,,2024-02-01T00:00:00',
                         'bob,a1,cpu,,3600,,,2024-01-20T00:00:00')
        out = self.path('out_su.csv')
        jobs, no_su, paths = report(path, out, self.path('out'), default_config(),
                                    ['user', 'account'], None)
        self.assertEqual((jobs, no_su), (3, 1))
        rows = self.read(out)
        self.assertEqual(rows[0][-6:], ['core_hours', 'cpu_hours', 'gpu_hours', 'mem_gb_hours',
                                        'su_weight', 'su'])
        self.assertEqual(rows[1][-6:], ['4', '2', '', '1', '1', '4'])
        self.assertEqual(rows[3][-6:], ['', '', '', '', '1', ''])
        self.assertEqual(self.read(paths['user']), [
            ['user', 'jobs', 'core_hours', 'cpu_hours', 'gpu_hours', 'mem_gb_hours', 'su',
             'avg_su_per_job'],
            ['alice', '2', '5', '2', '0', '1', '5', '2.5'],
            ['bob', '1', '0', '0', '0', '0', '0', '0']])
        for written in [out] + list(paths.values()):
            self.assertEqual(stat.S_IMODE(os.stat(written).st_mode), 0o600)

    def test_period(self):
        path = self.jobs('alice,a1,gpu,4,3600,,,2024-01-15T10:00:00',
                         'alice,a1,gpu,4,3600,,,2024-02-15T10:00:00',
                         'bob,a1,gpu,1,3600,,,')
        _jobs, _no, paths = report(path, self.path('o_su.csv'), self.path('o'), default_config(),
                                   ['user'], 'month')
        rows = self.read(paths['user'])
        self.assertEqual(rows[0][:2], ['month', 'user'])
        self.assertEqual([r[:3] for r in rows[1:]], [['', 'bob', '1'], ['2024-01', 'alice', '1'],
                                                    ['2024-02', 'alice', '1']])

    def test_auto_dimensions(self):
        path = self.write('j.csv', 'user,account,queue,cpus,walltime_used\nu,a,,1,3600\n')
        _jobs, _no, paths = report(path, self.path('o_su.csv'), self.path('o'), default_config(),
                                   None, None)
        self.assertEqual(list(paths), ['user', 'account'])  # queue is blank throughout

    def test_largest_first(self):
        path = self.jobs('a,x,p,1,3600,,,', 'b,x,p,9,3600,,,', 'c,x,p,5,3600,,,')
        _jobs, _no, paths = report(path, self.path('o_su.csv'), self.path('o'), default_config(),
                                   ['user'], None)
        self.assertEqual([r[0] for r in self.read(paths['user'])[1:]], ['b', 'c', 'a'])

    def test_json_lines_in_and_out(self):
        path = self.write('j.jsonl', json.dumps({'user': 'u', 'cpus': '2', 'walltime_used': '3600',
                                                 'mem_used': None}) + '\n')
        out = self.path('o_su.jsonl')
        report(path, out, self.path('o'), default_config(), ['user'], None)
        with open(out, encoding='utf-8') as fh:
            record = json.loads(fh.readline())
        self.assertEqual((record['su'], record['mem_gb_hours'], record['mem_used']), ('2', None, None))

    def test_errors(self):
        path = self.jobs('alice,a1,gpu,4,3600,,,')
        with self.assertRaisesRegex(SUError, 'no qos column'):
            report(path, self.path('o_su.csv'), self.path('o'), default_config(), ['qos'], None)
        with self.assertRaisesRegex(SUError, 'is empty'):
            report(self.write('e.csv', ''), self.path('o_su.csv'), self.path('o'),
                   default_config(), ['user'], None)
        again = self.write('su.csv', 'user,su\nu,1\n')
        with self.assertRaisesRegex(SUError, 'already has su'):
            report(again, self.path('o_su.csv'), self.path('o'), default_config(), ['user'], None)


class MainTest(ReportCase):
    def run_main(self, *args):
        out, err = io.StringIO(), io.StringIO()
        with redirect_stdout(out), redirect_stderr(err):
            rc = main(['su'] + list(args))
        return rc, out.getvalue(), err.getvalue()

    def test_main(self):
        path = self.jobs('alice,a1,gpu,4,3600,,,')
        rc, out, err = self.run_main(path, self.path('o_su.csv'), self.path('o'), '-', 'user', '-')
        self.assertEqual((rc, err), (0, ''))
        self.assertIn('Jobs: 1\n', out)
        self.assertIn(f"Summary by user: {self.path('o')}_su_by_user.csv", out)

    def test_bad_arguments(self):
        path = self.jobs('alice,a1,gpu,4,3600,,,')
        for by, period in (('user,user', '-'), ('owner', '-'), ('', '-'), ('user', 'year')):
            with self.subTest(by=by, period=period):
                rc, _out, err = self.run_main(path, self.path('o_su.csv'), self.path('o'), '-',
                                              by, period)
                self.assertEqual(rc, 1)
                self.assertIn('ERROR', err)
        self.assertEqual(self.run_main()[0], 2)
        rc, _out, err = self.run_main(self.path('missing.csv'), self.path('o_su.csv'),
                                      self.path('o'), '-', 'user', '-')
        self.assertEqual(rc, 1)
        self.assertIn('could not read', err)


if __name__ == '__main__':
    unittest.main()
