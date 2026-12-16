"""UGE/SGE job history: parse qacct output into the standard job CSV."""

import csv
import os
import sys
from datetime import datetime

from sjexport.common import ExportStats, FieldCoverage, debug_record
from sjexport.units import qacct_mem_mb

VERBOSE = os.environ.get('VERBOSE', '0') == '1'
DEBUG   = os.environ.get('DEBUG',   '0') == '1'

# Standardized columns, plus UGE-specific PE fields
FIELDNAMES = [
    'scheduler', 'scheduler_version',
    'user', 'group', 'account', 'job_id', 'job_name', 'queue',
    'cpus_req', 'mem_req', 'nodes', 'nodelist', 'submit_time',
    'start_time', 'end_time', 'exit_status', 'pe_name', 'slots',
    'mem_used', 'cpu_time_used', 'walltime_used',
    'priority', 'cpus_alloc', 'nodes_estimated'
]

# UGE date formats, e.g. "Mon Jan  1 00:00:00 2024"
QACCT_DATE_FORMATS = ['%a %b %d %H:%M:%S %Y', '%m/%d/%Y %H:%M:%S']

# qacct date fields and the column each one fills. qacct prints qsub_time;
# submission_time is kept for builds that use that name.
QACCT_DATE_FIELDS = {
    'qsub_time': 'submit_time',
    'submission_time': 'submit_time',
    'start_time': 'start_time',
    'end_time': 'end_time',
}

# Post-process records to work out node counts for PE jobs.
# 'nodes' is set only when it is known. When the layout can't be known, the
# old heuristic (24 cores per node) goes in 'nodes_estimated' instead (#25).
ASSUMED_CORES_PER_NODE = 24


def estimate_nodes(slots):
    return str(max(1, (slots + ASSUMED_CORES_PER_NODE - 1) // ASSUMED_CORES_PER_NODE))


def qacct_seconds(value):
    """A qacct time in seconds as a float: '8118', '8118.000' or '8118.000s'."""
    value = (value or '').strip()
    if value.endswith('s'):
        value = value[:-1]
    return float(value)


def parse_qacct_date(value):
    """Convert a qacct date to 'YYYY-MM-DD HH:MM:SS', or '' if it isn't one."""
    for fmt in QACCT_DATE_FORMATS:
        try:
            return datetime.strptime(value, fmt).strftime('%Y-%m-%d %H:%M:%S')
        except ValueError:
            continue
    return ''


def apply_qacct_field(record, key, value):
    """Map one qacct field onto the record's standard fields.

    Fields are applied in the order qacct prints them: taskid extends the
    job ID that jobnumber set, and exit_status replaces failed.
    """
    # Map UGE fields to standard fields
    if key == 'qname':
        record['queue'] = value

    elif key == 'hostname':
        record['nodelist'] = value
        # Don't set nodes count here - will calculate after parsing all fields

    elif key == 'group':
        record['group'] = value

    elif key == 'owner':
        record['user'] = value

    elif key == 'project':
        record['account'] = value

    elif key == 'department':
        if 'account' not in record:
            record['account'] = value

    elif key == 'jobname':
        record['job_name'] = value

    elif key == 'jobnumber':
        record['job_id'] = value
        record['job_number'] = value

    elif key == 'taskid':
        # Array job task ID
        task_id = value
        if task_id != 'undefined' and 'job_id' in record:
            record['job_id'] = f"{record['job_id']}.{task_id}"

    elif key == 'slots':
        record['slots'] = value
        record['cpus_req'] = value
        # Slots represents actual allocated CPUs
        record['cpus_alloc'] = value

    elif key == 'priority':
        # Job priority value (decimal)
        record['priority'] = value

    elif key == 'granted_pe':
        # Parallel environment name (e.g., "mpi", "smp", "openmpi")
        # If this is set, the job used a PE and may span multiple nodes
        if value != 'NONE' and value != 'undefined':
            record['pe_name'] = value
            record['is_parallel'] = True
        else:
            record['no_pe'] = True

    elif key == 'pe_taskid':
        # Parallel environment task ID
        if value != 'undefined':
            record['pe_tasks'] = value

    elif key == 'maxvmem':
        # Peak virtual memory USED (not requested), in bytes
        record['maxvmem_mb'] = qacct_mem_mb(value)

    elif key == 'cpu':
        # CPU time used (in seconds)
        try:
            record['cpu_time_used'] = str(qacct_seconds(value))
        except (TypeError, ValueError, OverflowError, OSError):
            pass  # not a number or time: leave the field blank

    elif key in ('wallclock', 'ru_wallclock'):
        # Walltime used (in seconds) — field is ru_wallclock in standard qacct output
        try:
            record['walltime_used'] = str(int(qacct_seconds(value)))
        except (TypeError, ValueError, OverflowError, OSError):
            pass  # not a number or time: leave the field blank

    elif key == 'ru_maxrss':
        # Peak resident set size, in KB: the fallback for mem_used
        # when maxvmem isn't reported
        record['ru_maxrss_mb'] = qacct_mem_mb(value, 1024)

    elif key in QACCT_DATE_FIELDS:
        # Parse UGE date format; a value that isn't a date leaves the field as it was
        iso_time = parse_qacct_date(value)
        if iso_time:
            record[QACCT_DATE_FIELDS[key]] = iso_time

    elif key == 'failed':
        # Exit status (0 = success, non-zero = failure)
        record['exit_status'] = value

    elif key == 'exit_status':
        record['exit_status'] = value


def split_qacct_line(line):
    """Split a "key          value" line into (key, value), or return None.

    Keys have no spaces, so the first run of whitespace ends the key. qacct
    pads keys to 13 characters, so a 12-character key such as ru_wallclock
    is followed by a single space. Indented lines are not fields.
    """
    if line and not line[0].isspace():
        parts = line.split(None, 1)
        if len(parts) == 2:
            return parts[0], parts[1].strip()
    return None


def parse_qacct_records(lines):
    """Parse qacct output lines into a list of record dicts (see iter_qacct_records)."""
    return list(iter_qacct_records(lines))


def iter_qacct_records(lines):
    """Yield one record dict per job with a job number, as qacct output is read.

    qacct output format:
    ==============================================================
    qname        queue_name
    hostname     hostname
    group        group_name
    owner        username
    ...
    ==============================================================
    """
    current_record = {}
    in_record = False

    for line in lines:
        line = line.rstrip()

        # Record separator
        if line.startswith('===='):
            if current_record and 'job_number' in current_record:
                yield current_record
            current_record = {}
            in_record = True
            continue

        # Skip empty lines
        if not line.strip():
            continue

        # Skip header/summary lines
        if line.startswith('ACCOUNTING SUMMARY') or line.startswith('Total'):
            continue

        # Parse key-value pairs
        if in_record:
            field = split_qacct_line(line)
            if field:
                apply_qacct_field(current_record, *field)

    # Add last record
    if current_record and 'job_number' in current_record:
        yield current_record


def fill_node_count(rec, pe_configs):
    """Set the record's 'nodes', or 'nodes_estimated' when the layout isn't known.

    pe_configs maps a PE name to its config dict, whose 'slots_per_host' is
    'SMP', a number, or anything else (fill_up, round_robin) for a layout
    that depends on runtime placement.
    """
    if rec.get('nodes'):
        return
    if rec.get('no_pe'):
        # Non-PE job: always a single host
        rec['nodes'] = '1'
        return
    if not rec.get('is_parallel'):
        return  # granted_pe not reported: leave nodes blank
    try:
        slots = int(rec.get('slots', ''))
    except ValueError:
        return  # slot count not reported: nothing to compute from
    pe_config = pe_configs.get(rec.get('pe_name', ''))
    slots_per_host = pe_config['slots_per_host'] if pe_config else ''
    if slots_per_host == 'SMP':
        # All slots on one host
        rec['nodes'] = '1'
    elif slots_per_host.isdigit() and int(slots_per_host) > 0:
        # Fixed slots per host: the node count follows from the slot count
        per_host = int(slots_per_host)
        rec['nodes'] = str(max(1, (slots + per_host - 1) // per_host))
    else:
        # fill_up, round_robin, unknown rule, or no PE config: the layout
        # depends on runtime placement and can't be determined from qacct.
        rec['nodes_estimated'] = estimate_nodes(slots)


def job_output_row(rec, scheduler, scheduler_version):
    """Turn a parsed record into a CSV row with every column in FIELDNAMES."""
    # Ensure all fields exist with defaults
    row = {k: rec.get(k, '') for k in FIELDNAMES}
    row['mem_used'] = rec.get('maxvmem_mb') or rec.get('ru_maxrss_mb', '')
    row['scheduler'] = scheduler
    row['scheduler_version'] = scheduler_version

    # Values the scheduler didn't report stay blank (#25). The slot count
    # is in its own 'slots' column.
    return row


if __name__ == '__main__':
    temp_file = sys.argv[1]
    pe_config_file = sys.argv[2]
    output_file = sys.argv[3]
    scheduler = sys.argv[4] if len(sys.argv) > 4 else 'uge'
    scheduler_version = f"{sys.argv[5]} {sys.argv[6]}".strip() if len(sys.argv) > 6 else 'unknown'

    # Read PE configurations
    pe_configs = {}
    try:
        with open(pe_config_file) as f:
            reader = csv.DictReader(f)
            for row in reader:
                pe_configs[row['pe_name']] = {
                    'allocation_rule': row['allocation_rule'],
                    'slots_per_host': row['slots_per_host']
                }
        print(f"Loaded {len(pe_configs)} PE configurations", file=sys.stderr)
    except Exception:
        print("No PE configurations available", file=sys.stderr)

    # Each job is written as it is read, so memory stays flat however many
    # jobs qacct prints.
    coverage = FieldCoverage(FIELDNAMES)
    stats = ExportStats()
    with open(temp_file) as f, open(output_file, 'w', newline='') as csvfile:
        writer = csv.DictWriter(csvfile, fieldnames=FIELDNAMES)
        writer.writeheader()
        for rec in iter_qacct_records(f):
            fill_node_count(rec, pe_configs)
            row = job_output_row(rec, scheduler, scheduler_version)
            if DEBUG:
                debug_record(scheduler, row['job_id'], row, FIELDNAMES)
            writer.writerow(row)
            coverage.add(row)
            stats.add(row)

    print(f"Parsed {coverage.records} job records from qacct", file=sys.stderr)
    coverage.report()
    print(f"Wrote {coverage.records} records to {output_file}", file=sys.stderr)
    stats.report()
