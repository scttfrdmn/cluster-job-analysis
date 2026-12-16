"""PBS job history: parse accounting log records into the standard job CSV."""

import bz2
import csv
import gzip
import os
import re
import sys
from datetime import datetime

from sjexport.common import debug_record, field_coverage_summary

VERBOSE = os.environ.get('VERBOSE', '0') == '1'
DEBUG   = os.environ.get('DEBUG',   '0') == '1'

FIELDNAMES = [
    'scheduler', 'scheduler_version',
    'user', 'group', 'account', 'job_id', 'job_name', 'queue',
    'cpus_req', 'mem_req', 'nodes', 'nodelist', 'submit_time',
    'start_time', 'end_time', 'exit_status',
    'mem_used', 'cpu_time_used', 'walltime_used', 'cpus_alloc'
]

# The time at the start of every accounting record (local time)
RECORD_TIME_FORMAT = '%m/%d/%Y %H:%M:%S'

PBS_SIZE_RE = re.compile(r'^(\d+(?:\.\d+)?)(b|kb|mb|gb|tb|pb)?$')
PBS_SIZE_BYTES = {'b': 1, 'kb': 1024, 'mb': 1024 ** 2, 'gb': 1024 ** 3,
                  'tb': 1024 ** 4, 'pb': 1024 ** 5}

# PBS accounting format:
# timestamp;record_type;job_id;attribute=value;attribute=value;...
#
# Record types:
# E = End (completed job) - this is what we want
# S = Start
# Q = Queue
# D = Delete
# A = Abort


def parse_end_record(line):
    """Split an accounting log line into (timestamp, job_id, attrs) if it is an E record.

    Returns None for blank lines, comments, lines with fewer than four fields
    and records of any other type. attrs maps each attribute=value pair.
    """
    line = line.strip()
    if not line or line.startswith('#'):
        return None

    parts = line.split(';')
    if len(parts) < 4:
        return None

    timestamp, record_type, job_id = parts[0:3]

    # We only want 'E' (End) records for completed jobs
    if record_type != 'E':
        return None

    # Parse attributes (key=value pairs)
    attrs = {}
    for i in range(3, len(parts)):
        if '=' in parts[i]:
            key, value = parts[i].split('=', 1)
            attrs[key] = value
    return timestamp, job_id, attrs


def epoch_to_iso(value):
    """Convert seconds since the epoch to local 'YYYY-MM-DD HH:MM:SS', or ''."""
    try:
        return datetime.fromtimestamp(int(value)).strftime('%Y-%m-%d %H:%M:%S')
    except (TypeError, ValueError, OverflowError, OSError):
        return ''  # not a number or time: leave the field blank


def record_time_to_iso(value):
    """Convert an accounting record's own timestamp ('01/15/2024 09:35:12') to ISO, or ''."""
    try:
        return datetime.strptime(value.strip(), RECORD_TIME_FORMAT).strftime('%Y-%m-%d %H:%M:%S')
    except (AttributeError, ValueError):
        return ''


def end_time_of(timestamp, attrs):
    """When the job ended: the E record's end= attribute (epoch seconds),
    else the time the record was written, which is the same moment."""
    return epoch_to_iso(attrs.get('end', '')) or record_time_to_iso(timestamp)


def pbs_mem_mb(value, default_unit):
    """Convert a PBS size ("8gb", "1.5gb", "8192mb", "8388608kb", "2tb") to whole MB, or ''.

    PBS sizes are 1024-based: b, kb, mb, gb, tb and pb, any case, with an
    optional decimal. default_unit applies when there is no suffix. Anything
    else (including word sizes such as "8mw") is left blank rather than guessed.
    """
    match = PBS_SIZE_RE.match((value or '').strip().lower())
    if not match:
        return ''
    size = float(match.group(1)) * PBS_SIZE_BYTES[match.group(2) or default_unit]
    return str(int(size // (1024 * 1024)))


def hms_to_seconds(value):
    """Convert a PBS duration "HH:MM:SS" to whole seconds, or ''."""
    parts = value.split(':')
    if len(parts) == 3:
        try:
            h, m, s = parts
            return str(int(h)*3600 + int(m)*60 + int(s))
        except (TypeError, ValueError, OverflowError, OSError):
            pass  # not a number or time: leave the field blank
    return ''


def parse_torque_nodes(nodes_spec):
    """Read (nodes, cpus) from a Torque Resource_List.nodes spec; either may be ''.

    "2:ppn=16" means 2 nodes, 16 procs per node. Other forms are "2" and
    "1:ppn=4:mem=8gb". A spec naming a host ("node07:ppn=4") gives no node
    count, so the CPU count is just ppn.
    """
    nodes = ''
    cpus = ''
    match = re.search(r'^(\d+)', nodes_spec)
    if match:
        num_nodes = int(match.group(1))
        nodes = str(num_nodes)

    ppn_match = re.search(r'ppn=(\d+)', nodes_spec)
    if ppn_match:
        ppn = int(ppn_match.group(1))
        if nodes:
            cpus = str(num_nodes * ppn)
        else:
            cpus = str(ppn)
    return nodes, cpus


def exec_slot_count(slots):
    """CPUs in one exec_host entry's slot part: '0' is 1, '0*4' is 4 (PBS Pro),
    '0-31' is 32 and '0,2,4-7' is 6 (Torque). None if it can't be read."""
    if '*' in slots:
        _index, _star, count = slots.partition('*')
        return int(count) if count.isdigit() else None
    total = 0
    for item in slots.split(','):
        match = re.match(r'^(\d+)(?:-(\d+))?$', item.strip())
        if not match:
            return None
        lo, hi = match.group(1), match.group(2)
        total += int(hi) - int(lo) + 1 if hi and int(hi) >= int(lo) else 1
    return total


def parse_exec_host(exec_host):
    """Read (host names in order, allocated CPU count) from an exec_host value.

    Forms: "node1/0+node1/1+node2/0" (one CPU per entry), "node1/0*2+node2/0*4"
    (PBS Pro: host/index*cpus) and "node1/0-31+node2/0-31" (Torque ranges).
    The count is 0 if any entry can't be read, so no partial count is reported.
    """
    hosts = []
    cpu_count = 0
    for part in (exec_host or '').split('+'):
        host, sep, slots = part.strip().partition('/')
        if not host:
            continue
        if host not in hosts:
            hosts.append(host)
        count = exec_slot_count(slots) if sep else None
        if count is None:
            cpu_count = None
        elif cpu_count is not None:
            cpu_count += count
    return hosts, cpu_count or 0


def end_record_to_row(timestamp, job_id, attrs, scheduler, scheduler_version):
    """Build the CSV row for one E record from parse_end_record()."""
    # Extract standard fields
    record = {
        'scheduler': scheduler,
        'scheduler_version': scheduler_version,
        'user': attrs.get('user', ''),
        'group': attrs.get('group', ''),
        'account': attrs.get('account', attrs.get('Account_Name', '')),
        'job_id': job_id,
        'job_name': attrs.get('jobname', ''),
        'queue': attrs.get('queue', ''),
        'cpus_req': '',
        'mem_req': '',
        'nodes': '',
        'nodelist': '',
        'submit_time': '',
        'start_time': '',
        'end_time': end_time_of(timestamp, attrs),
        'exit_status': attrs.get('Exit_status', ''),
        'mem_used': '',
        'cpu_time_used': '',
        'walltime_used': '',
        'cpus_alloc': ''
    }

    # Parse resource requests
    # PBS Pro: Resource_List.ncpus, Resource_List.mem, Resource_List.nodect
    # Torque: Resource_List.nodes, Resource_List.mem

    # CPUs REQUESTED
    if 'Resource_List.ncpus' in attrs:
        record['cpus_req'] = attrs['Resource_List.ncpus']
    elif 'Resource_List.nodes' in attrs:
        record['nodes'], record['cpus_req'] = parse_torque_nodes(attrs['Resource_List.nodes'])

    # Memory: a request without a unit is in MB
    if 'Resource_List.mem' in attrs:
        record['mem_req'] = pbs_mem_mb(attrs['Resource_List.mem'], 'mb')

    # Nodes count
    if 'Resource_List.nodect' in attrs:
        record['nodes'] = attrs['Resource_List.nodect']

    # Execution hosts
    if 'exec_host' in attrs:
        hosts, cpu_count = parse_exec_host(attrs['exec_host'])
        if hosts:
            record['nodelist'] = ','.join(hosts)
            if not record['nodes']:
                record['nodes'] = str(len(hosts))
        if cpu_count > 0:
            record['cpus_alloc'] = str(cpu_count)

    # Submit time (ctime = creation time)
    if 'ctime' in attrs:
        record['submit_time'] = epoch_to_iso(attrs['ctime'])

    # Start time
    if 'start' in attrs:
        record['start_time'] = epoch_to_iso(attrs['start'])

    # Resource usage (actual consumption): memory without a unit is in KB
    if 'resources_used.mem' in attrs:
        record['mem_used'] = pbs_mem_mb(attrs['resources_used.mem'], 'kb')

    if 'resources_used.cput' in attrs:
        record['cpu_time_used'] = hms_to_seconds(attrs['resources_used.cput'])

    if 'resources_used.walltime' in attrs:
        record['walltime_used'] = hms_to_seconds(attrs['resources_used.walltime'])

    # Values the scheduler didn't report stay blank (#25).
    return record


if __name__ == '__main__':
    scheduler = sys.argv[1] if len(sys.argv) > 1 else 'pbs'
    scheduler_version = f"{sys.argv[2]} {sys.argv[3]}".strip() if len(sys.argv) > 3 else 'unknown'
    acct_files = sys.argv[4:-1]
    output_file = sys.argv[-1]

    print(f"Processing {len(acct_files)} accounting files...", file=sys.stderr)

    records = []
    files_processed = 0
    records_found = 0

    for acct_file in acct_files:
        files_processed += 1
        basename = os.path.basename(acct_file)
        if files_processed % 10 == 0:
            print(f"  Processing file {files_processed}/{len(acct_files)}: {basename}", file=sys.stderr)

        # Open file (handle gzip and bz2)
        if acct_file.endswith('.gz'):
            opener = gzip.open
        elif acct_file.endswith('.bz2'):
            opener = bz2.open
        else:
            opener = open

        try:
            with opener(acct_file, 'rt') as f:
                for line in f:
                    end_record = parse_end_record(line)
                    if end_record is None:
                        continue

                    records_found += 1
                    record = end_record_to_row(*end_record, scheduler, scheduler_version)

                    if DEBUG:
                        # Every column but the scheduler ones
                        debug_record(scheduler, record['job_id'], record, FIELDNAMES[2:])

                    records.append(record)

        except Exception as e:
            print(f"Warning: Error processing {basename}: {e}", file=sys.stderr)
            continue

    print(f"\nParsed {records_found} job records from {files_processed} files", file=sys.stderr)

    # Write CSV
    field_coverage_summary(records, FIELDNAMES)

    with open(output_file, 'w', newline='') as csvfile:
        writer = csv.DictWriter(csvfile, fieldnames=FIELDNAMES)
        writer.writeheader()
        writer.writerows(records)

    print(f"Wrote {len(records)} records to {output_file}", file=sys.stderr)

    # Print statistics
    print("\n" + "="*80, file=sys.stderr)
    print("EXPORT STATISTICS", file=sys.stderr)
    print("="*80, file=sys.stderr)

    unique_users = len({r['user'] for r in records if r['user']})
    unique_groups = len({r['group'] for r in records if r['group']})
    unique_queues = len({r['queue'] for r in records if r['queue']})

    print(f"\nJobs exported: {len(records):,}", file=sys.stderr)
    print(f"Unique users: {unique_users:,}", file=sys.stderr)
    print(f"Unique groups: {unique_groups:,}", file=sys.stderr)
    print(f"Unique queues: {unique_queues:,}", file=sys.stderr)

    # Date range
    dates_with_jobs = [r['submit_time'] for r in records if r['submit_time']]
    if dates_with_jobs:
        min_date = min(dates_with_jobs)
        max_date = max(dates_with_jobs)
        print(f"Date range: {min_date[:10]} to {max_date[:10]}", file=sys.stderr)

    print(file=sys.stderr)
