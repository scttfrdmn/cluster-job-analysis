"""Large scheduler outputs for the benchmarks: generate.py <jobs> <out_dir>

Copies tests/fixtures to out_dir, then replaces each scheduler's job history
with <jobs> jobs, made by repeating the fixture's own records with new job
IDs, users and accounts. The text stays in each scheduler's real format, so
the exporters parse it exactly as they parse the fixtures. The mock commands
in tests/docker/mock-bin print it when SJE_FIXTURES=out_dir.

Users cycle through USERS names and accounts through ACCOUNTS, so the
anonymizer has a realistic number of IDs to assign.
"""

import os
import re
import shutil
import sys

FIXTURES = os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', 'fixtures')
USERS = 500
ACCOUNTS = 100
FIRST_ID = 100000


def user(i):
    return f'user{i % USERS:04d}'


def account(i):
    return f'proj{i % ACCOUNTS:03d}'


def read(*parts):
    with open(os.path.join(FIXTURES, *parts), encoding='utf-8') as fh:
        return fh.read()


def slurm(jobs, out):
    """sacct --parsable2: a job row and its step rows per job."""
    lines = read('slurm', 'sacct_parsable2.txt').splitlines()
    header = lines[0].split('|')
    col = {name: header.index(name) for name in ('User', 'Account', 'JobID', 'JobIDRaw')}
    # Templates: the complete jobs with steps at the top of the fixture
    groups, current = [], None
    for line in lines[1:]:
        fields = line.split('|')
        if len(fields) != len(header):
            continue
        if '.' not in fields[col['JobID']]:
            current = [fields]
            groups.append(current)
        elif current is not None:
            current.append(fields)
    templates = [g for g in groups if len(g) > 1 and g[0][col['JobID']].isdigit()]
    out.write(lines[0] + '\n')
    for i in range(jobs):
        job_id = str(FIRST_ID + i)
        for fields in templates[i % len(templates)]:
            row = list(fields)
            for name in ('JobID', 'JobIDRaw'):
                _old, dot, step = row[col[name]].partition('.')
                row[col[name]] = job_id + dot + step
            if row[col['User']]:
                row[col['User']] = user(i)
            row[col['Account']] = account(i)
            out.write('|'.join(row) + '\n')


def pbs(jobs, out):
    """An accounting log: Q, S and E records per job."""
    records = {}
    for line in read('pbs', '20240115').splitlines():
        parts = line.split(';', 3)
        if len(parts) == 4:
            records.setdefault(parts[2], []).append(parts)
    templates = [r for r in records.values() if any(p[1] == 'E' for p in r)]
    for i in range(jobs):
        job_id = f'{FIRST_ID + i}.pbs'
        for when, kind, _old, attrs in templates[i % len(templates)]:
            attrs = re.sub(r'(^|;)user=[^;]*', rf'\1user={user(i)}', attrs)
            attrs = re.sub(r'(^|;)(project|account|Account_Name)=[^;]*', rf'\1\2={account(i)}', attrs)
            out.write(f'{when};{kind};{job_id};{attrs}\n')


def uge(jobs, out):
    """qacct -j: one block per job, each starting with a line of '='."""
    text = read('uge', 'qacct.txt')
    blocks = [b for b in re.split(r'^=+\n', text, flags=re.M) if 'jobnumber' in b]
    for i in range(jobs):
        block = blocks[i % len(blocks)]
        block = re.sub(r'^(jobnumber\s+)\S+', rf'\g<1>{FIRST_ID + i}', block, flags=re.M)
        block = re.sub(r'^(owner\s+)\S+', rf'\g<1>{user(i)}', block, flags=re.M)
        block = re.sub(r'^((?:account|project)\s+)\S+', rf'\g<1>{account(i)}', block, flags=re.M)
        out.write('=' * 62 + '\n' + block)


def htcondor(jobs, out):
    """condor_history -af: a header line, then one tab-separated line per job."""
    lines = read('htcondor', 'condor_history.txt').splitlines()
    header = lines[0].split('\t')
    owner, cluster = header.index('Owner'), header.index('ClusterId')
    groups = [header.index(n) for n in ('AcctGroup', 'AccountingGroup') if n in header]
    templates = [line.split('\t') for line in lines[1:] if line.strip()]
    out.write(lines[0] + '\n')
    for i in range(jobs):
        row = list(templates[i % len(templates)])
        row[owner] = user(i)
        row[cluster] = str(FIRST_ID + i)
        for g in groups:
            if row[g] not in ('', 'undefined'):
                row[g] = f'{account(i)}.{user(i)}' if '.' in row[g] else account(i)
        out.write('\t'.join(row) + '\n')


def lsf_records(name):
    """bhist -l or bacct -l records, split on the dashed separator lines."""
    text = read('lsf', name)
    return [r for r in re.split(r'^-{20,}\n', text, flags=re.M) if 'Job <' in r]


def lsf_job(record, i):
    record = re.sub(r'Job <[^>]+>', f'Job <{FIRST_ID + i}>', record, count=1)
    record = re.sub(r'User <[^>]+>', f'User <{user(i)}>', record, count=1)
    return re.sub(r'Project <[^>]+>', f'Project <{account(i)}>', record, count=1)


def lsf(jobs, out, name):
    templates = [r for r in lsf_records(name) if re.search(r'Job <\d+>', r)]
    for i in range(jobs):
        out.write(lsf_job(templates[i % len(templates)], i))
        out.write('-' * 78 + '\n\n')


def main(argv):
    if len(argv) != 3 or not argv[1].isdigit():
        print('usage: generate.py <jobs> <out_dir>', file=sys.stderr)
        return 2
    jobs, out_dir = int(argv[1]), argv[2]
    if os.path.exists(out_dir):
        print(f'{out_dir} exists; give a new directory', file=sys.stderr)
        return 1
    shutil.copytree(FIXTURES, out_dir)
    targets = (
        (('slurm', 'sacct_parsable2.txt'), slurm),
        (('pbs', '20240115'), pbs),
        (('uge', 'qacct.txt'), uge),
        (('htcondor', 'condor_history.txt'), htcondor),
        (('lsf', 'bhist_l.txt'), lambda n, out: lsf(n, out, 'bhist_l.txt')),
        (('lsf', 'bacct_l.txt'), lambda n, out: lsf(n, out, 'bacct_l.txt')),
    )
    for parts, write in targets:
        with open(os.path.join(out_dir, *parts), 'w', encoding='utf-8') as out:
            write(jobs, out)
    return 0


if __name__ == '__main__':
    sys.exit(main(sys.argv))
