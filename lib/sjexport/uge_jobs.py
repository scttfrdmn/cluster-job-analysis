"""UGE/SGE job history: parse qacct output into the standard job CSV."""

import csv
import os
import re
import sys
from datetime import datetime

from sjexport.common import debug_record, field_coverage_summary
from sjexport.units import qacct_mem_mb

VERBOSE = os.environ.get('VERBOSE', '0') == '1'
DEBUG   = os.environ.get('DEBUG',   '0') == '1'







# Post-process records to work out node counts for PE jobs.
# 'nodes' is set only when it is known. When the layout can't be known, the
# old heuristic (24 cores per node) goes in 'nodes_estimated' instead (#25).
ASSUMED_CORES_PER_NODE = 24


def estimate_nodes(slots):
    return str(max(1, (slots + ASSUMED_CORES_PER_NODE - 1) // ASSUMED_CORES_PER_NODE))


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

    with open(temp_file) as f:
        lines = f.readlines()

    # qacct output format:
    # ==============================================================
    # qname        queue_name
    # hostname     hostname
    # group        group_name
    # owner        username
    # ...
    # ==============================================================

    records = []
    current_record = {}
    in_record = False

    for line in lines:
        line = line.rstrip()

        # Record separator
        if line.startswith('===='):
            if current_record and 'job_number' in current_record:
                records.append(current_record)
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
        # Format: "key          value" (multiple spaces)
        if in_record and len(line) > 0 and not line.startswith(' '):
            # Split on whitespace, but key and value are separated by multiple spaces
            parts = re.split(r'\s{2,}', line, maxsplit=1)
            if len(parts) == 2:
                key = parts[0].strip()
                value = parts[1].strip()

                # Map UGE fields to standard fields
                if key == 'qname':
                    current_record['queue'] = value

                elif key == 'hostname':
                    current_record['nodelist'] = value
                    # Don't set nodes count here - will calculate after parsing all fields

                elif key == 'group':
                    current_record['group'] = value

                elif key == 'owner':
                    current_record['user'] = value

                elif key == 'project':
                    current_record['account'] = value

                elif key == 'department':
                    if 'account' not in current_record:
                        current_record['account'] = value

                elif key == 'jobname':
                    current_record['job_name'] = value

                elif key == 'jobnumber':
                    current_record['job_id'] = value
                    current_record['job_number'] = value

                elif key == 'taskid':
                    # Array job task ID
                    task_id = value
                    if task_id != 'undefined' and 'job_id' in current_record:
                        current_record['job_id'] = f"{current_record['job_id']}.{task_id}"

                elif key == 'slots':
                    current_record['slots'] = value
                    current_record['cpus_req'] = value
                    # Slots represents actual allocated CPUs
                    current_record['cpus_alloc'] = value

                elif key == 'priority':
                    # Job priority value (decimal)
                    current_record['priority'] = value

                elif key == 'granted_pe':
                    # Parallel environment name (e.g., "mpi", "smp", "openmpi")
                    # If this is set, the job used a PE and may span multiple nodes
                    if value != 'NONE' and value != 'undefined':
                        current_record['pe_name'] = value
                        current_record['is_parallel'] = True
                    else:
                        current_record['no_pe'] = True

                elif key == 'pe_taskid':
                    # Parallel environment task ID
                    if value != 'undefined':
                        current_record['pe_tasks'] = value

                elif key == 'maxvmem':
                    # Peak virtual memory USED (not requested), in bytes
                    current_record['maxvmem_mb'] = qacct_mem_mb(value)

                elif key == 'cpu':
                    # CPU time used (in seconds)
                    try:
                        current_record['cpu_time_used'] = str(float(value))
                    except (TypeError, ValueError, OverflowError, OSError):
                        pass  # not a number or time: leave the field blank

                elif key in ('wallclock', 'ru_wallclock'):
                    # Walltime used (in seconds) — field is ru_wallclock in standard qacct output
                    try:
                        current_record['walltime_used'] = str(int(float(value)))
                    except (TypeError, ValueError, OverflowError, OSError):
                        pass  # not a number or time: leave the field blank

                elif key == 'ru_maxrss':
                    # Peak resident set size, in KB: the fallback for mem_used
                    # when maxvmem isn't reported
                    current_record['ru_maxrss_mb'] = qacct_mem_mb(value, 1024)

                elif key == 'submission_time':
                    # Parse UGE date format
                    # Format: "Mon Jan  1 00:00:00 2024"
                    try:
                        # Try different formats
                        for fmt in ['%a %b %d %H:%M:%S %Y', '%m/%d/%Y %H:%M:%S']:
                            try:
                                dt = datetime.strptime(value, fmt)
                                current_record['submit_time'] = dt.strftime('%Y-%m-%d %H:%M:%S')
                                break
                            except ValueError:
                                continue
                    except (TypeError, ValueError, OverflowError, OSError):
                        pass  # not a number or time: leave the field blank

                elif key == 'start_time':
                    try:
                        for fmt in ['%a %b %d %H:%M:%S %Y', '%m/%d/%Y %H:%M:%S']:
                            try:
                                dt = datetime.strptime(value, fmt)
                                current_record['start_time'] = dt.strftime('%Y-%m-%d %H:%M:%S')
                                break
                            except ValueError:
                                continue
                    except (TypeError, ValueError, OverflowError, OSError):
                        pass  # not a number or time: leave the field blank

                elif key == 'end_time':
                    try:
                        for fmt in ['%a %b %d %H:%M:%S %Y', '%m/%d/%Y %H:%M:%S']:
                            try:
                                dt = datetime.strptime(value, fmt)
                                current_record['end_time'] = dt.strftime('%Y-%m-%d %H:%M:%S')
                                break
                            except ValueError:
                                continue
                    except (TypeError, ValueError, OverflowError, OSError):
                        pass  # not a number or time: leave the field blank

                elif key == 'failed':
                    # Exit status (0 = success, non-zero = failure)
                    current_record['exit_status'] = value

                elif key == 'exit_status':
                    current_record['exit_status'] = value

    # Add last record
    if current_record and 'job_number' in current_record:
        records.append(current_record)


    for rec in records:
        if rec.get('nodes'):
            continue
        if rec.get('no_pe'):
            # Non-PE job: always a single host
            rec['nodes'] = '1'
            continue
        if not rec.get('is_parallel'):
            continue  # granted_pe not reported: leave nodes blank
        try:
            slots = int(rec.get('slots', ''))
        except ValueError:
            continue  # slot count not reported: nothing to compute from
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

    print(f"Parsed {len(records)} job records from qacct", file=sys.stderr)

    # Write CSV with standardized columns (plus UGE-specific PE fields)
    fieldnames = [
        'scheduler', 'scheduler_version',
        'user', 'group', 'account', 'job_id', 'job_name', 'queue',
        'cpus_req', 'mem_req', 'nodes', 'nodelist', 'submit_time',
        'start_time', 'end_time', 'exit_status', 'pe_name', 'slots',
        'mem_used', 'cpu_time_used', 'walltime_used',
        'priority', 'cpus_alloc', 'nodes_estimated'
    ]

    output_records = []
    for rec in records:
        # Ensure all fields exist with defaults
        row = {k: rec.get(k, '') for k in fieldnames}
        row['mem_used'] = rec.get('maxvmem_mb') or rec.get('ru_maxrss_mb', '')
        row['scheduler'] = scheduler
        row['scheduler_version'] = scheduler_version

        # Values the scheduler didn't report stay blank (#25). The slot count
        # is in its own 'slots' column.

        if DEBUG:
            debug_record(scheduler, row['job_id'], row, fieldnames)

        output_records.append(row)

    field_coverage_summary(output_records, fieldnames)

    with open(output_file, 'w', newline='') as csvfile:
        writer = csv.DictWriter(csvfile, fieldnames=fieldnames)
        writer.writeheader()
        writer.writerows(output_records)

    print(f"Wrote {len(output_records)} records to {output_file}", file=sys.stderr)

    # Print statistics
    print("\n" + "="*80, file=sys.stderr)
    print("EXPORT STATISTICS", file=sys.stderr)
    print("="*80, file=sys.stderr)

    unique_users = len({r['user'] for r in output_records if r['user']})
    unique_groups = len({r['group'] for r in output_records if r['group']})
    unique_queues = len({r['queue'] for r in output_records if r['queue']})
    pe_jobs = len([r for r in output_records if r.get('pe_name')])
    unique_pes = len({r.get('pe_name', '') for r in output_records if r.get('pe_name')})

    print(f"\nJobs exported: {len(output_records):,}", file=sys.stderr)
    print(f"Unique users: {unique_users:,}", file=sys.stderr)
    print(f"Unique groups: {unique_groups:,}", file=sys.stderr)
    print(f"Unique queues: {unique_queues:,}", file=sys.stderr)
    if pe_jobs > 0:
        print(f"PE jobs: {pe_jobs:,} ({pe_jobs*100//len(output_records)}%)", file=sys.stderr)
        print(f"Unique PEs: {unique_pes:,}", file=sys.stderr)

    # Date range
    dates_with_jobs = [r['submit_time'] for r in output_records if r['submit_time']]
    if dates_with_jobs:
        min_date = min(dates_with_jobs)
        max_date = max(dates_with_jobs)
        print(f"Date range: {min_date[:10]} to {max_date[:10]}", file=sys.stderr)

    print(file=sys.stderr)
