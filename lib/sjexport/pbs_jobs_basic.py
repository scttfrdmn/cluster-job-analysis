"""PBS job history, basic exporter: parse daily accounting files into a job CSV."""

import csv
import gzip
import os
import re
import sys
from glob import glob

from sjexport.common import debug_record, field_coverage_summary
from sjexport.pbs_jobs import epoch_to_iso, parse_end_record

VERBOSE = os.environ.get('VERBOSE', '0') == '1'
DEBUG   = os.environ.get('DEBUG',   '0') == '1'

FIELDNAMES = [
    'scheduler', 'scheduler_version',
    'user', 'group', 'account', 'job_id', 'job_name', 'queue',
    'cpus', 'mem_req', 'nodes', 'nodelist', 'submit_time',
    'start_time', 'end_time', 'exit_status'
]


def select_accounting_files(paths, start_date, end_date):
    """Keep the accounting files named for a day from start_date to end_date (YYYYMMDD).

    PBS accounting files: YYYYMMDD or YYYYMMDD.gz
    """
    acct_files = []
    for f in paths:
        basename = os.path.basename(f).replace('.gz', '')
        # Check if filename is a date
        if re.match(r'^\d{8}$', basename):
            if start_date <= basename <= end_date:
                acct_files.append(f)
    return acct_files


def end_record_to_row(timestamp, job_id, attrs, scheduler, scheduler_version):
    """Build the CSV row for one E record from parse_end_record()."""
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
        # The record's timestamp (seconds since epoch) is when the job ended
        'end_time': epoch_to_iso(timestamp),
        'exit_status': attrs.get('Exit_status', ''),
    }

    # Parse submit time (ctime)
    if 'ctime' in attrs:
        record['submit_time'] = epoch_to_iso(attrs['ctime'])

    # Parse start time
    if 'start' in attrs:
        record['start_time'] = epoch_to_iso(attrs['start'])
    return record


if __name__ == '__main__':
    acct_dir = sys.argv[1]
    start_date = sys.argv[2]
    end_date = sys.argv[3]
    output_file = sys.argv[4]
    scheduler = sys.argv[5] if len(sys.argv) > 5 else 'pbs'
    scheduler_version = sys.argv[6] if len(sys.argv) > 6 else 'unknown'

    # Find accounting files in date range
    acct_files = select_accounting_files(sorted(glob(os.path.join(acct_dir, '*'))),
                                         start_date, end_date)

    print(f"Found {len(acct_files)} accounting files", file=sys.stderr)

    # Parse PBS accounting format
    # Format: timestamp;record_type;job_id;key=value;key=value;...
    records = []

    for acct_file in acct_files:
        print(f"Processing {os.path.basename(acct_file)}...", file=sys.stderr)

        # Handle gzipped files
        if acct_file.endswith('.gz'):
            opener = gzip.open
        else:
            opener = open

        with opener(acct_file, 'rt') as f:
            for line in f:
                # We want 'E' (End) records for completed jobs
                end_record = parse_end_record(line)
                if end_record is None:
                    continue

                record = end_record_to_row(*end_record, scheduler, scheduler_version)

                if DEBUG:
                    # Every column but the scheduler ones
                    debug_record(scheduler, record['job_id'], record, FIELDNAMES[2:])
                records.append(record)

    print(f"Parsed {len(records)} job records", file=sys.stderr)

    # Write CSV
    field_coverage_summary(records, FIELDNAMES)

    with open(output_file, 'w', newline='') as csvfile:
        writer = csv.DictWriter(csvfile, fieldnames=FIELDNAMES)
        writer.writeheader()
        writer.writerows(records)

    print(f"Wrote {len(records)} records to {output_file}", file=sys.stderr)
