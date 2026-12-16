"""Benchmarks: time and peak memory of each exporter, the anonymizer and su_report.sh.

    python3 -I tests/bench/bench.py [--jobs 1000,10000,100000] [--schedulers slurm,lsf,...]
                                    [--check] [--keep DIR]

For each job count it generates scheduler output with tests/bench/generate.py,
runs every scheduler's main exporter against it through the mock commands in
tests/docker/mock-bin, and, on the SLURM export, the JSON Lines conversion,
the anonymizer and su_report.sh. It prints a Markdown table.

--check fails (exit 1) if a step misses the targets in issue #3, scaled to
the job count: an export of 100K jobs in 2 minutes, anonymizing 100K jobs in
30 seconds, and every step under 500 MB. It also fails if a step writes a
different number of rows than there are jobs.
"""

import argparse
import os
import shutil
import subprocess
import sys
import tempfile
import time

BENCH_DIR = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.abspath(os.path.join(BENCH_DIR, '..', '..'))
MOCK_BIN = os.path.join(REPO, 'tests', 'docker', 'mock-bin')

EXPORTERS = {
    'slurm': ('export_with_users.sh', '2024-01-15', '2024-01-15'),
    'lsf': ('export_lsf_comprehensive.sh', '2024/01/15', '2024/01/15'),
    'pbs': ('export_pbs_comprehensive.sh', '20240115', '20240115'),
    'uge': ('export_uge_comprehensive.sh', '01/15/2024', '01/15/2024'),
    'htcondor': ('export_htcondor_data.sh', '30'),
}

# Seconds per 100K jobs, and MB for any step (issue #3)
TARGETS = {'export': 120.0, 'anonymize': 30.0}
MEMORY_MB = 500.0

# Peak RSS of one command and its descendants, from a fresh process so that
# earlier steps don't count. ru_maxrss is KB on Linux and bytes on macOS.
MEASURE = '''
import resource, subprocess, sys
rc = subprocess.run(sys.argv[1:], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL).returncode
peak = resource.getrusage(resource.RUSAGE_CHILDREN).ru_maxrss
print(rc, peak / (1024 * 1024) if sys.platform == 'darwin' else peak / 1024)
'''


def measure(command, cwd, env):
    """(seconds, peak MB) for a command; raises if it fails."""
    start = time.monotonic()
    done = subprocess.run([sys.executable, '-I', '-c', MEASURE] + command, cwd=cwd, env=env,
                          stdout=subprocess.PIPE, universal_newlines=True,  # noqa: UP021 (3.6)
                          check=True)
    seconds = time.monotonic() - start
    rc, peak = done.stdout.split()
    if rc != '0':
        raise RuntimeError(f"{' '.join(command)} exited {rc} (in {cwd})")
    return seconds, float(peak)


def one_file(directory, prefix, suffix):
    names = [n for n in os.listdir(directory) if n.startswith(prefix) and n.endswith(suffix)]
    if len(names) != 1:
        raise RuntimeError(f'expected one {prefix}*{suffix} in {directory}, found {names}')
    return names[0]


def rows_in(path):
    with open(path, encoding='utf-8') as fh:
        return sum(1 for _ in fh) - 1


def run(jobs, schedulers, root):
    """Benchmark one job count; yields (step, jobs, rows, seconds, peak MB)."""
    fixtures = os.path.join(root, 'fixtures')
    subprocess.run([sys.executable, '-I', os.path.join(BENCH_DIR, 'generate.py'), str(jobs), fixtures],
                   check=True)
    for scheduler in schedulers:
        work = os.path.join(root, scheduler)
        os.mkdir(work)
        env = dict(os.environ, SJE_FIXTURES=fixtures, PBS_ACCT_DIR=os.path.join(fixtures, 'pbs'),
                   SECURITY_LOG=os.path.join(work, 'security.log'),
                   PATH=os.path.join(MOCK_BIN, scheduler) + os.pathsep + os.environ['PATH'])
        script, *dates = EXPORTERS[scheduler]
        seconds, peak = measure(['bash', os.path.join(REPO, script)] + dates, work, env)
        csv = one_file(work, f'{scheduler}_jobs_with_users_', '.csv')
        yield f'{scheduler} export', jobs, rows_in(os.path.join(work, csv)), seconds, peak
        if scheduler != 'slurm':
            continue

        # The rest on the SLURM export, the largest and most used
        jsonl_dir = os.path.join(work, 'jsonl')
        os.mkdir(jsonl_dir)
        seconds, peak = measure(['bash', os.path.join(REPO, script), '--format', 'jsonl'] + dates,
                                jsonl_dir, env)
        yield 'slurm export --format jsonl', jobs, None, seconds, peak
        seconds, peak = measure(['bash', os.path.join(REPO, 'anonymize_cluster_data.sh'), '--yes',
                                 csv, 'anon.csv', 'mapping.json'], work, env)
        yield 'anonymize', jobs, rows_in(os.path.join(work, 'anon.csv')), seconds, peak
        seconds, peak = measure(['bash', os.path.join(REPO, 'su_report.sh'), csv, 'su'], work, env)
        yield 'su_report', jobs, rows_in(os.path.join(work, 'su_su.csv')), seconds, peak


def target(step, jobs):
    """The time limit for a step at this job count, or None."""
    kind = 'anonymize' if step == 'anonymize' else 'export' if 'export' in step else None
    return None if kind is None else TARGETS[kind] * jobs / 100000


def main(argv):
    parser = argparse.ArgumentParser(description=__doc__.split('\n')[0])
    parser.add_argument('--jobs', default='1000,10000,100000')
    parser.add_argument('--schedulers', default=','.join(EXPORTERS))
    parser.add_argument('--check', action='store_true', help='fail if a target is missed')
    parser.add_argument('--keep', help='keep the generated data and outputs in this new directory')
    args = parser.parse_args(argv[1:])
    counts = [int(n) for n in args.jobs.split(',')]
    schedulers = args.schedulers.split(',')
    unknown = set(schedulers) - set(EXPORTERS)
    if unknown:
        parser.error(f"unknown scheduler(s): {', '.join(sorted(unknown))}")

    print('| Step | Jobs | Rows out | Seconds | Jobs/s | Peak MB | Target |')
    print('|---|---:|---:|---:|---:|---:|---|')
    failures = []
    for jobs in counts:
        if args.keep:
            root = os.path.join(args.keep, str(jobs))
            os.makedirs(root)
        else:
            root = tempfile.mkdtemp(prefix=f'sje-bench-{jobs}-')
        try:
            for step, n, rows, seconds, peak in run(jobs, schedulers, root):
                limit = target(step, n)
                # Every step writes one row per job: fewer or more is a bug
                ok = ((limit is None or seconds <= limit) and peak <= MEMORY_MB
                      and rows in (None, n))
                if not ok:
                    failures.append(step)
                goal = f'< {limit:g} s, < {MEMORY_MB:g} MB' if limit else f'< {MEMORY_MB:g} MB'
                print(f"| {step} | {n} | {'' if rows is None else rows} | {seconds:.2f} | "
                      f"{n / seconds:,.0f} | {peak:.0f} | {goal}{'' if ok else ' **MISSED**'} |",
                      flush=True)
        finally:
            if not args.keep:
                shutil.rmtree(root)
    if failures and args.check:
        print(f"\nMissed targets: {', '.join(failures)}", file=sys.stderr)
        return 1
    return 0


if __name__ == '__main__':
    sys.exit(main(sys.argv))
