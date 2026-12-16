"""PBS job history, basic exporter: parse daily accounting files into a job CSV."""

import csv
import os
import re
import sys
from datetime import datetime
from glob import glob

from sjexport.common import debug_record, field_coverage_summary

VERBOSE = os.environ.get('VERBOSE', '0') == '1'
DEBUG   = os.environ.get('DEBUG',   '0') == '1'


if __name__ == '__main__':
    acct_dir = sys.argv[1]
    start_date = sys.argv[2]
    end_date = sys.argv[3]
    output_file = sys.argv[4]
    scheduler = sys.argv[5] if len(sys.argv) > 5 else 'pbs'
    scheduler_version = sys.argv[6] if len(sys.argv) > 6 else 'unknown'

    # Find accounting files in date range
    # PBS accounting files: YYYYMMDD or YYYYMMDD.gz
    acct_files = []
    for f in sorted(glob(os.path.join(acct_dir, '*'))):
        basename = os.path.basename(f).replace('.gz', '')
        # Check if filename is a date
        if re.match(r'^\d{8}$', basename):
            if start_date <= basename <= end_date:
                acct_files.append(f)

    print(f"Found {len(acct_files)} accounting files", file=sys.stderr)

    # Parse PBS accounting format
    # Format: timestamp;record_type;job_id;key=value;key=value;...
    records = []

    for acct_file in acct_files:
        print(f"Processing {os.path.basename(acct_file)}...", file=sys.stderr)

        # Handle gzipped files
        if acct_file.endswith('.gz'):
            import gzip
            opener = gzip.open
        else:
            opener = open

        with opener(acct_file, 'rt') as f:
            for line in f:
                line = line.strip()
                if not line or line.startswith('#'):
                    continue

                parts = line.split(';')
                if len(parts) < 4:
                    continue

                timestamp, record_type, job_id = parts[0:3]

                # We want 'E' (End) records for completed jobs
                if record_type != 'E':
                    continue

                # Parse key=value pairs
                attrs = {}
                for i in range(3, len(parts)):
                    if '=' in parts[i]:
                        key, value = parts[i].split('=', 1)
                        attrs[key] = value

                # Convert timestamp (seconds since epoch)
                try:
                    dt = datetime.fromtimestamp(int(timestamp))
                    end_time = dt.strftime('%Y-%m-%d %H:%M:%S')
                except Exception:
                    end_time = ''

                # Extract job info
                record = {
                    'scheduler': scheduler,
                    'scheduler_version': scheduler_version,
                    'user': attrs.get('user', ''),
                    'group': attrs.get('group', ''),
                    'account': attrs.get('account', attrs.get('Account_Name', '')),
                    'job_id': job_id,
                    'job_name': attrs.get('jobname', ''),
                    'queue': attrs.get('queue', ''),
                    # Blank when not reported (#25). Resource_List.nodes is a
                    # node spec such as "2:ppn=8", not a CPU count.
                    'cpus': attrs.get('Resource_List.ncpus', ''),
                    'mem_req': attrs.get('Resource_List.mem', ''),
                    'nodes': attrs.get('Resource_List.nodect', ''),
                    'nodelist': attrs.get('exec_host', ''),
                    'submit_time': '',  # Parse from ctime if available
                    'start_time': '',   # Parse from start if available
                    'end_time': end_time,
                    'exit_status': attrs.get('Exit_status', ''),
                }

                # Parse submit time (ctime)
                if 'ctime' in attrs:
                    try:
                        dt = datetime.fromtimestamp(int(attrs['ctime']))
                        record['submit_time'] = dt.strftime('%Y-%m-%d %H:%M:%S')
                    except (TypeError, ValueError, OverflowError, OSError):
                        pass  # not a number or time: leave the field blank

                # Parse start time
                if 'start' in attrs:
                    try:
                        dt = datetime.fromtimestamp(int(attrs['start']))
                        record['start_time'] = dt.strftime('%Y-%m-%d %H:%M:%S')
                    except (TypeError, ValueError, OverflowError, OSError):
                        pass  # not a number or time: leave the field blank

                if DEBUG:
                    debug_record(scheduler, record['job_id'], record, [
                        'user', 'group', 'account', 'job_id', 'job_name', 'queue',
                        'cpus', 'mem_req', 'nodes', 'nodelist', 'submit_time',
                        'start_time', 'end_time', 'exit_status'
                    ])
                records.append(record)

    print(f"Parsed {len(records)} job records", file=sys.stderr)

    # Write CSV
    fieldnames = [
        'scheduler', 'scheduler_version',
        'user', 'group', 'account', 'job_id', 'job_name', 'queue',
        'cpus', 'mem_req', 'nodes', 'nodelist', 'submit_time',
        'start_time', 'end_time', 'exit_status'
    ]

    field_coverage_summary(records, fieldnames)

    with open(output_file, 'w', newline='') as csvfile:
        writer = csv.DictWriter(csvfile, fieldnames=fieldnames)
        writer.writeheader()
        writer.writerows(records)

    print(f"Wrote {len(records)} records to {output_file}", file=sys.stderr)
