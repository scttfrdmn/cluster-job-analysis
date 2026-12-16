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


if __name__ == '__main__':
    scheduler = sys.argv[1] if len(sys.argv) > 1 else 'pbs'
    scheduler_version = f"{sys.argv[2]} {sys.argv[3]}".strip() if len(sys.argv) > 3 else 'unknown'
    acct_files = sys.argv[4:-1]
    output_file = sys.argv[-1]

    print(f"Processing {len(acct_files)} accounting files...", file=sys.stderr)

    # PBS accounting format:
    # timestamp;record_type;job_id;attribute=value;attribute=value;...
    #
    # Record types:
    # E = End (completed job) - this is what we want
    # S = Start
    # Q = Queue
    # D = Delete
    # A = Abort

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
                    line = line.strip()
                    if not line or line.startswith('#'):
                        continue

                    # Parse PBS accounting line
                    parts = line.split(';')
                    if len(parts) < 4:
                        continue

                    timestamp_str = parts[0]
                    record_type = parts[1]
                    job_id = parts[2]

                    # We only want 'E' (End) records for completed jobs
                    if record_type != 'E':
                        continue

                    records_found += 1

                    # Parse attributes (key=value pairs)
                    attrs = {}
                    for i in range(3, len(parts)):
                        if '=' in parts[i]:
                            key, value = parts[i].split('=', 1)
                            attrs[key] = value

                    # Convert timestamp (seconds since epoch)
                    try:
                        dt = datetime.fromtimestamp(int(timestamp_str))
                        end_time = dt.strftime('%Y-%m-%d %H:%M:%S')
                    except Exception:
                        end_time = ''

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
                        'end_time': end_time,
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
                        # Torque format: "2:ppn=16" means 2 nodes, 16 procs per node
                        nodes_spec = attrs['Resource_List.nodes']
                        # Parse formats like "2", "2:ppn=16", "1:ppn=4:mem=8gb"
                        match = re.search(r'^(\d+)', nodes_spec)
                        if match:
                            num_nodes = int(match.group(1))
                            record['nodes'] = str(num_nodes)

                        ppn_match = re.search(r'ppn=(\d+)', nodes_spec)
                        if ppn_match:
                            ppn = int(ppn_match.group(1))
                            if record['nodes']:
                                record['cpus_req'] = str(num_nodes * ppn)
                            else:
                                record['cpus_req'] = str(ppn)

                    # Memory
                    if 'Resource_List.mem' in attrs:
                        mem_str = attrs['Resource_List.mem']
                        # Parse formats: "8gb", "8192mb", "8388608kb"
                        mem_match = re.match(r'(\d+)(gb|mb|kb)?', mem_str.lower())
                        if mem_match:
                            mem_value = int(mem_match.group(1))
                            mem_unit = mem_match.group(2) if mem_match.group(2) else 'mb'

                            # Convert to MB
                            if mem_unit == 'gb':
                                mem_mb = mem_value * 1024
                            elif mem_unit == 'kb':
                                mem_mb = mem_value // 1024
                            else:  # mb
                                mem_mb = mem_value

                            record['mem_req'] = str(mem_mb)

                    # Nodes count
                    if 'Resource_List.nodect' in attrs:
                        record['nodes'] = attrs['Resource_List.nodect']

                    # Execution hosts
                    if 'exec_host' in attrs:
                        exec_host = attrs['exec_host']
                        # Format: "node1/0+node1/1+node2/0" or "node1/0*2+node2/0*4"
                        # Extract unique node names
                        nodes = re.findall(r'([^/+*]+)/', exec_host)
                        if nodes:
                            unique_nodes = list(set(nodes))
                            record['nodelist'] = ','.join(unique_nodes)
                            if not record['nodes']:
                                record['nodes'] = str(len(unique_nodes))

                        # Count allocated CPUs from exec_host
                        # Format: "node1/0*2+node2/0*4" means 2+4=6 CPUs
                        # Format: "node1/0+node1/1" means 1+1=2 CPUs (no multiplier)
                        cpu_count = 0
                        for part in exec_host.split('+'):
                            if '*' in part:
                                # Has multiplier: "node1/0*4"
                                multiplier_match = re.search(r'\*(\d+)', part)
                                if multiplier_match:
                                    cpu_count += int(multiplier_match.group(1))
                            else:
                                # No multiplier: "node1/0" means 1 CPU
                                cpu_count += 1

                        if cpu_count > 0:
                            record['cpus_alloc'] = str(cpu_count)

                    # Submit time (ctime = creation time)
                    if 'ctime' in attrs:
                        try:
                            dt = datetime.fromtimestamp(int(attrs['ctime']))
                            record['submit_time'] = dt.strftime('%Y-%m-%d %H:%M:%S')
                        except (TypeError, ValueError, OverflowError, OSError):
                            pass  # not a number or time: leave the field blank

                    # Start time
                    if 'start' in attrs:
                        try:
                            dt = datetime.fromtimestamp(int(attrs['start']))
                            record['start_time'] = dt.strftime('%Y-%m-%d %H:%M:%S')
                        except (TypeError, ValueError, OverflowError, OSError):
                            pass  # not a number or time: leave the field blank

                    # Resource usage (actual consumption)
                    if 'resources_used.mem' in attrs:
                        mem_str = attrs['resources_used.mem']
                        mem_match = re.match(r'(\d+)(gb|mb|kb)?', mem_str.lower())
                        if mem_match:
                            mem_value = int(mem_match.group(1))
                            mem_unit = mem_match.group(2) if mem_match.group(2) else 'kb'
                            if mem_unit == 'gb':
                                mem_mb = mem_value * 1024
                            elif mem_unit == 'kb':
                                mem_mb = mem_value // 1024
                            else:
                                mem_mb = mem_value
                            record['mem_used'] = str(mem_mb)

                    if 'resources_used.cput' in attrs:
                        cput_str = attrs['resources_used.cput']
                        parts = cput_str.split(':')
                        if len(parts) == 3:
                            try:
                                h, m, s = parts
                                record['cpu_time_used'] = str(int(h)*3600 + int(m)*60 + int(s))
                            except (TypeError, ValueError, OverflowError, OSError):
                                pass  # not a number or time: leave the field blank

                    if 'resources_used.walltime' in attrs:
                        wall_str = attrs['resources_used.walltime']
                        parts = wall_str.split(':')
                        if len(parts) == 3:
                            try:
                                h, m, s = parts
                                record['walltime_used'] = str(int(h)*3600 + int(m)*60 + int(s))
                            except (TypeError, ValueError, OverflowError, OSError):
                                pass  # not a number or time: leave the field blank

                    # Values the scheduler didn't report stay blank (#25).

                    if DEBUG:
                        debug_record(scheduler, record['job_id'], record, [
                            'user', 'group', 'account', 'job_id', 'job_name', 'queue',
                            'cpus_req', 'mem_req', 'nodes', 'nodelist', 'submit_time',
                            'start_time', 'end_time', 'exit_status',
                            'mem_used', 'cpu_time_used', 'walltime_used', 'cpus_alloc'
                        ])

                    records.append(record)

        except Exception as e:
            print(f"Warning: Error processing {basename}: {e}", file=sys.stderr)
            continue

    print(f"\nParsed {records_found} job records from {files_processed} files", file=sys.stderr)

    # Write CSV
    fieldnames = [
        'scheduler', 'scheduler_version',
        'user', 'group', 'account', 'job_id', 'job_name', 'queue',
        'cpus_req', 'mem_req', 'nodes', 'nodelist', 'submit_time',
        'start_time', 'end_time', 'exit_status',
        'mem_used', 'cpu_time_used', 'walltime_used', 'cpus_alloc'
    ]

    field_coverage_summary(records, fieldnames)

    with open(output_file, 'w', newline='') as csvfile:
        writer = csv.DictWriter(csvfile, fieldnames=fieldnames)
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
