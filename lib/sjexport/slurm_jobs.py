"""SLURM job history: parse sacct --parsable2 output into the standard job CSV."""

import csv
import os
import re
import sys
from datetime import datetime, timedelta

from sjexport.common import debug_record

VERBOSE = os.environ.get('VERBOSE', '0') == '1'
DEBUG   = os.environ.get('DEBUG',   '0') == '1'

# Jobs that started this close to the squeue snapshot are not judged, to
# allow for clock differences between this host and the controller.
RUNAWAY_MARGIN = timedelta(minutes=5)
TIME_FORMAT = '%Y-%m-%dT%H:%M:%S'

DURATION_BLANKS = {'', 'INVALID', 'Unknown', 'N/A', 'None'}
DURATION_RE = re.compile(r'^(?:(\d+)-)?(?:(\d+):)?(\d+):(\d+(?:\.\d+)?)$')
TIME_BLANKS = {'', 'Unknown', 'None', 'N/A'}
MEM_UNITS = {'K': 1.0 / 1024, 'M': 1.0, 'G': 1024.0, 'T': 1024.0 ** 2, 'P': 1024.0 ** 3}


def print_field_coverage(counts, n, fieldnames):
    """Always-on: print % of records where each column is non-empty."""
    if n == 0:
        print("\nNo jobs found in the date range (0 records)", file=sys.stderr)
        return
    print(f"\nField coverage ({n} records):", file=sys.stderr)
    for f in fieldnames:
        if f in ('scheduler', 'scheduler_version'):
            continue
        count = counts[f]
        pct = count * 100 // n
        flag = ' ← empty' if count == 0 else (' ← partial' if pct < 50 else '')
        print(f"  {f:25s} {pct:3d}%{flag}", file=sys.stderr)


def parse_slurm_duration(value):
    """Convert [D-][HH:]MM:SS[.fff] to seconds (as a string).

    Returns '' for values sacct uses to mean "no value", and None for
    anything else that can't be parsed, so the caller can count it.
    """
    value = (value or '').strip()
    if value in DURATION_BLANKS:
        return ''
    m = DURATION_RE.match(value)
    if not m:
        return None
    days, hours, minutes, seconds = m.groups()
    total = (int(days or 0) * 86400 + int(hours or 0) * 3600
             + int(minutes) * 60 + float(seconds))
    return repr(round(total, 6))


def parse_mem_mb(value):
    """Convert a sacct memory value (1234K, 9M, 1.5G, or bytes) to MB."""
    value = (value or '').strip()
    if not value:
        return None
    unit = value[-1].upper()
    try:
        if unit in MEM_UNITS:
            return float(value[:-1]) * MEM_UNITS[unit]
        return float(value) / (1024 * 1024)
    except ValueError:
        return None


def tres_value(tres_str, key):
    """Return the value for key (e.g. 'mem') in a TRES string, or ''."""
    for component in (tres_str or '').split(','):
        name, sep, value = component.strip().partition('=')
        if sep and name == key:
            return value
    return ''


def parse_tres_allocation(tres_str):
    """
    Parse TRES format to extract GPU count and types.

    TRES format: cpu=16,mem=32G,node=1,gres/gpu=2,gres/gpu:v100=2
    Returns: (gpu_count_str, gpu_types_str)

    Examples:
      "cpu=16,gres/gpu=2,gres/gpu:v100=2" -> ("2", "v100:2")
      "cpu=16,gres/gpu=4,gres/gpu:v100=2,gres/gpu:a100=2" -> ("4", "a100:2,v100:2")
      "cpu=16,mem=32G" -> ("", "")
    """
    if not tres_str or not tres_str.strip():
        return "", ""

    gpu_count = ""
    gpu_types = {}
    for component in tres_str.split(','):
        component = component.strip()
        if '=' not in component:
            continue
        key, value = component.split('=', 1)
        if key == 'gres/gpu':
            if value.isdigit():
                gpu_count = str(int(value))
        elif key.startswith('gres/gpu:'):
            gpu_type = key.split(':', 1)[1]
            if value.isdigit() and int(value) > 0:
                gpu_types[gpu_type] = int(value)

    # Sort GPU types by count descending (dominant type first)
    sorted_types = sorted(gpu_types.items(), key=lambda x: (-x[1], x[0]))
    gpu_types_str = ','.join(f"{gpu_type}:{count}" for gpu_type, count in sorted_types)
    return gpu_count, gpu_types_str


def detect_node_type(gpu_count_str, partition, qos):
    """
    Classify node type based on GPU presence, partition, and QoS.

    Priority order:
      1. GPU presence (hardware-based) -> "gpu"
      2. Partition name patterns -> gpu/highmem/largemem
      3. QoS name hints -> resource type
      4. Default -> "compute"
    """
    if gpu_count_str and gpu_count_str != "0":
        return "gpu"
    for hint in ((partition or '').lower(), (qos or '').lower()):
        if 'gpu' in hint:
            return "gpu"
        if 'highmem' in hint or 'high-mem' in hint:
            return "highmem"
        if 'largemem' in hint or 'large-mem' in hint or 'bigmem' in hint:
            return "largemem"
    return "compute"


def parse_time(value):
    try:
        return datetime.strptime(value, TIME_FORMAT)
    except (TypeError, ValueError):
        return None


def blank_if(value, blanks):
    value = (value or '').strip()
    return '' if value in blanks else value


def walltime_req_seconds(timelimit_raw):
    """TimelimitRaw is in minutes; UNLIMITED/Partition_Limit give ''."""
    value = (timelimit_raw or '').strip()
    return str(int(value) * 60) if value.isdigit() else ''


def format_mb(mb):
    return '' if mb is None else str(int(mb))


def format_number(value):
    """A recorded number as text: whole numbers without a decimal point."""
    if value is None:
        return ''
    return str(int(value)) if value == int(value) else repr(round(value, 2))


def parse_number(value):
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    return number if number >= 0 else None


def slurm_version_at_least(version, major, minor):
    m = re.search(r'(\d+)\.(\d+)', version or '')
    return bool(m) and (int(m.group(1)), int(m.group(2))) >= (major, minor)


def split_req_mem(req_mem, job_total):
    """Return (value without suffix, basis): per_node, per_cpu, job or ''.

    job_total: whether a ReqMem without a suffix is the job's total, which it
    is from Slurm 21.08 on.
    """
    value = (req_mem or '').strip()
    if value.endswith('n'):
        return value[:-1], 'per_node'
    if value.endswith('c'):
        return value[:-1], 'per_cpu'
    if value and job_total:
        return value, 'job'
    return value, ''


def read_snapshot_keys(lines):
    """The (JobIDRaw, Submit) pairs in an squeue snapshot of 'id|submit' lines."""
    keys = set()
    for line in lines:
        job_raw, _sep, submit = line.strip().partition('|')
        if job_raw:
            keys.add((job_raw.strip(), submit.strip()))
    return keys


def runaway_flag(row, snapshot_keys, judge_before):
    """'yes', 'no', or '' (not checked / not judged).

    snapshot_keys: the jobs squeue showed running, or None if there is no
    snapshot. judge_before: jobs that started after this aren't judged.
    """
    if snapshot_keys is None:
        return ''
    if not row.get('State', '').startswith('RUNNING'):
        return 'no'
    start = parse_time(row.get('Start', ''))
    if start is None or start > judge_before:
        return ''
    # Job IDs can be reused, so match on the raw ID and the submit time.
    key = (row.get('JobIDRaw', ''), row.get('Submit', ''))
    return 'no' if key in snapshot_keys else 'yes'


def parse_duration_field(row, field, unparsed):
    """A duration column in seconds; values that can't be read go to unparsed[field]."""
    value = row.get(field, '')
    seconds = parse_slurm_duration(value)
    if seconds is None:
        unparsed[field].append(value)
        return ''
    return seconds


def new_context(scheduler='slurm', scheduler_version='unknown',
                snapshot_keys=None, judge_before=None):
    """What build_record needs besides the job, and the counts it keeps."""
    return {
        'scheduler': scheduler,
        'scheduler_version': scheduler_version,
        # From Slurm 21.08 on, sacct's ReqMem is the job's total and has no
        # suffix. Older versions append 'n' (per node) or 'c' (per CPU).
        'reqmem_is_job_total': slurm_version_at_least(scheduler_version, 21, 8),
        'snapshot_keys': snapshot_keys,
        'judge_before': judge_before,
        'unparsed': {'TotalCPU': [], 'Elapsed': []},
        'stats': {'orphan_steps': 0, 'malformed': 0, 'rejoined': 0,
                  'runaway_jobs': 0, 'runaway_core_hours': 0.0},
    }


def build_record(job, ctx):
    """The output row for one job: its sacct row plus merged step usage."""
    row = job['row']
    stats = ctx['stats']
    cpu_seconds = parse_duration_field(row, 'TotalCPU', ctx['unparsed'])
    walltime_seconds = parse_duration_field(row, 'Elapsed', ctx['unparsed'])

    # ReqMem: the suffix (older Slurm) or the version says what it counts.
    # The value is exported as reported; mem_req_basis records the basis.
    mem_req, mem_req_basis = split_req_mem(row.get('ReqMem', ''), ctx['reqmem_is_job_total'])

    partition = row.get('Partition', '')
    qos = row.get('QOS', '')
    gpu_count, gpu_types = parse_tres_allocation(row.get('AllocTRES', ''))
    gpu_req, _req_types = parse_tres_allocation(row.get('ReqTRES', ''))

    flag = runaway_flag(row, ctx['snapshot_keys'], ctx['judge_before'])
    if flag == 'yes':
        stats['runaway_jobs'] += 1
        cpus = row.get('AllocCPUS', '')
        if cpus.isdigit() and walltime_seconds:
            stats['runaway_core_hours'] += int(cpus) * float(walltime_seconds) / 3600

    record = {
        'scheduler': ctx['scheduler'],
        'scheduler_version': ctx['scheduler_version'],
        'user': row.get('User', ''),
        'group': row.get('Group', ''),
        'account': row.get('Account', ''),
        'job_id': row.get('JobID', ''),
        'job_name': row.get('JobName', ''),
        'cpus_req': row.get('ReqCPUS', ''),
        'mem_req': mem_req,
        'nodes': row.get('NNodes', ''),
        'nodelist': row.get('NodeList', ''),
        'submit_time': row.get('Submit', ''),
        'start_time': row.get('Start', ''),
        'end_time': row.get('End', ''),
        'exit_status': row.get('ExitCode', ''),
        'status': row.get('State', ''),
        'mem_used': format_mb(job['max_rss']),
        'cpu_time_used': cpu_seconds,
        'walltime_used': walltime_seconds,
        'cpus_alloc': row.get('AllocCPUS', ''),
        'partition': partition,
        'qos': qos,
        'priority': row.get('Priority', ''),
        'reservation': row.get('Reservation', ''),
        'gpu_count': gpu_count,
        'gpu_types': gpu_types,
        'node_type': detect_node_type(gpu_count, partition, qos),
        'eligible_time': blank_if(row.get('Eligible', ''), TIME_BLANKS),
        'walltime_req': walltime_req_seconds(row.get('TimelimitRaw', '')),
        'gpu_req': gpu_req,
        'wait_reason': blank_if(row.get('Reason', ''), {'', 'None'}),
        'mem_used_total': format_mb(job['mem_total']),
        'runaway': flag,
        'mem_req_basis': mem_req_basis,
        'gpu_util_max': format_number(job.get('gpu_util')),
        'gpu_mem_max_mb': format_mb(job.get('gpu_mem')),
    }
    # Values the scheduler didn't report stay blank (#25).
    return record


def keep_largest(job, key, value):
    if value is not None and (job[key] is None or value > job[key]):
        job[key] = value


def merge_usage(job, row):
    """Keep the largest per-task peaks across the job's steps.

    MaxRSS and TRESUsageInMax are the step's largest task peak; TRESUsageInTot
    sums the task peaks. GPU usage (#24) is gres/gpuutil, a percent, and
    gres/gpumem, bytes with an optional K/M/G suffix, from TRESUsageInMax.
    A key Slurm didn't record leaves the value None, while a recorded 0 is kept.
    """
    keep_largest(job, 'max_rss', parse_mem_mb(row.get('MaxRSS', '')))
    keep_largest(job, 'mem_total', parse_mem_mb(tres_value(row.get('TRESUsageInTot', ''), 'mem')))
    usage_max = row.get('TRESUsageInMax', '')
    keep_largest(job, 'gpu_util', parse_number(tres_value(usage_max, 'gres/gpuutil') or None))
    keep_largest(job, 'gpu_mem', parse_mem_mb(tres_value(usage_max, 'gres/gpumem')))


def split_row(line, header, jobname_idx, stats):
    """One sacct --parsable2 line as a dict, or None if it can't be read.

    parsable2 doesn't escape '|'. A job name is the only free-text field
    requested, so extra pieces are folded back into it.
    """
    fields = line.split('|')
    if len(fields) < len(header):
        stats['malformed'] += 1
        return None
    if len(fields) > len(header):
        if jobname_idx is None:
            stats['malformed'] += 1
            return None
        extra = len(fields) - len(header)
        fields[jobname_idx:jobname_idx + extra + 1] = [
            '|'.join(fields[jobname_idx:jobname_idx + extra + 1])]
        stats['rejoined'] += 1
    return dict(zip(header, fields))


def iter_jobs(lines, header, stats):
    """Stream sacct rows, merging each job's step rows into it (#19).

    Yields {'row': job row, 'max_rss': MB, 'mem_total': MB, 'gpu_util': percent,
    'gpu_mem': MB}, each None if no row recorded it, once the job's last step
    has been read. A step that doesn't follow its
    job row is counted in stats['orphan_steps'] and skipped.
    """
    jobname_idx = header.index('JobName') if 'JobName' in header else None
    current = None
    for line in lines:
        line = line.rstrip('\n')
        if not line.strip():
            continue
        row = split_row(line, header, jobname_idx, stats)
        if row is None:
            continue

        job_id = row.get('JobID', '')
        if '.' in job_id:
            # Step row (12345.batch, 12345.extern, 12345.0, 123_4.batch,
            # 123+0.batch). Its usage is merged into the parent job.
            parent = job_id.split('.', 1)[0]
            if current is not None and parent == current['row'].get('JobID'):
                merge_usage(current, row)
            else:
                stats['orphan_steps'] += 1
            continue

        if current is not None:
            yield current
        current = {'row': row, 'max_rss': None, 'mem_total': None, 'gpu_util': None,
                   'gpu_mem': None}
        # Older Slurm versions also put usage on the job row.
        merge_usage(current, row)

    if current is not None:
        yield current


if __name__ == '__main__':
    temp_file = sys.argv[1]
    output_file = sys.argv[2]
    scheduler = sys.argv[3] if len(sys.argv) > 3 else 'slurm'
    scheduler_version = sys.argv[4] if len(sys.argv) > 4 else 'unknown'
    # Runaway check inputs: squeue snapshot file ('' if the check can't run),
    # the time the snapshot was taken, and why the check can't run.
    squeue_file = sys.argv[5] if len(sys.argv) > 5 else ''
    snapshot_time = sys.argv[6] if len(sys.argv) > 6 else ''
    runaway_note = sys.argv[7] if len(sys.argv) > 7 else 'no squeue snapshot was taken'

    # Standardized fieldnames matching LSF/PBS/UGE format. New columns go at the
    # end so existing readers keep working.
    fieldnames = [
        'scheduler', 'scheduler_version',
        'user', 'group', 'account', 'job_id', 'job_name',
        'cpus_req', 'mem_req', 'nodes', 'nodelist',
        'submit_time', 'start_time', 'end_time', 'exit_status', 'status',
        'mem_used', 'cpu_time_used', 'walltime_used', 'cpus_alloc',
        'partition', 'qos', 'priority', 'reservation',
        'gpu_count', 'gpu_types', 'node_type',
        'eligible_time', 'walltime_req', 'gpu_req', 'wait_reason',
        'mem_used_total', 'runaway', 'mem_req_basis',
        'gpu_util_max', 'gpu_mem_max_mb',
    ]


    # ---------------------------------------------------------------------------
    # Runaway check setup (#26)
    # ---------------------------------------------------------------------------

    snapshot_keys = None
    judge_before = None
    if squeue_file:
        snapshot_dt = parse_time(snapshot_time)
        if snapshot_dt is None:
            runaway_note = f"bad snapshot time {snapshot_time!r}"
        else:
            with open(squeue_file) as fh:
                snapshot_keys = read_snapshot_keys(fh)
            judge_before = snapshot_dt - RUNAWAY_MARGIN

    ctx = new_context(scheduler, scheduler_version, snapshot_keys, judge_before)
    stats = ctx['stats']
    unparsed = ctx['unparsed']

    # ---------------------------------------------------------------------------
    # Main loop: stream sacct output, merging step rows into their job (#19)
    # ---------------------------------------------------------------------------

    coverage = dict.fromkeys(fieldnames, 0)
    n_records = 0

    with open(temp_file) as infile, open(output_file, 'w', newline='') as csvfile:
        header_line = infile.readline()
        header = header_line.rstrip('\n').split('|') if header_line.strip() else []
        if VERBOSE:
            print(f"VERBOSE [{scheduler}]: sacct header fields: {header}", file=sys.stderr)

        writer = csv.DictWriter(csvfile, fieldnames=fieldnames)
        writer.writeheader()

        for job in iter_jobs(infile, header, stats):
            record = build_record(job, ctx)
            if DEBUG:
                debug_record(scheduler, record['job_id'], record, fieldnames)
            writer.writerow(record)
            n_records += 1
            for f in fieldnames:
                if record[f]:
                    coverage[f] += 1

    print_field_coverage(coverage, n_records, fieldnames)

    for field, values in unparsed.items():
        if values:
            sample = ', '.join(repr(v) for v in values[:3])
            print(f"WARNING: {len(values)} {field} value(s) could not be parsed and were "
                  f"left blank (e.g. {sample})", file=sys.stderr)
    if stats['orphan_steps']:
        print(f"WARNING: {stats['orphan_steps']} step row(s) did not follow their job row "
              "and were skipped", file=sys.stderr)
    if stats['malformed']:
        print(f"WARNING: {stats['malformed']} row(s) had too few fields and were skipped",
              file=sys.stderr)
    if stats['rejoined']:
        print(f"Note: {stats['rejoined']} job name(s) contained '|' and were rejoined",
              file=sys.stderr)

    if snapshot_keys is None:
        print(f"Runaway check: not run ({runaway_note}); 'runaway' column left blank",
              file=sys.stderr)
    else:
        print(f"Runaway check: {stats['runaway_jobs']} job(s) flagged as runaway "
              f"({stats['runaway_core_hours']:.1f} core-hours)", file=sys.stderr)

    print(f"Export complete: {output_file}", file=sys.stderr)
