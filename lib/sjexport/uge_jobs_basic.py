"""UGE/SGE job history, basic exporter: parse qacct output into a job CSV."""

import csv
import sys
from datetime import datetime

from sjexport.units import qacct_mem_mb

FIELDNAMES = [
    'scheduler', 'scheduler_version',
    'user', 'group', 'account', 'job_id', 'job_name', 'queue',
    'slots', 'mem_req', 'nodes', 'nodelist', 'submit_time',
    'start_time', 'end_time', 'exit_status', 'mem_used'
]


def split_qacct_records(lines):
    """Split qacct output lines into one {key: value} dict per record.

    Records are separated by lines of '='. Each other line is a key, then
    whitespace, then the value.
    """
    records = []
    current_record = {}

    for line in lines:
        line = line.strip()

        # New record separator
        if line.startswith('===='):
            if current_record:
                records.append(current_record)
                current_record = {}
            continue

        # Parse key-value pairs
        if line and not line.startswith('#'):
            parts = line.split(None, 1)
            if len(parts) == 2:
                key, value = parts
                current_record[key] = value.strip()

    # Add last record
    if current_record:
        records.append(current_record)
    return records


def parse_uge_date(date_str):
    """Convert a UGE date to ISO format; '' if not reported, unchanged if not a date."""
    if not date_str or date_str == '-':
        return ''
    # UGE format: "Mon Jan  1 00:00:00 2024"
    try:
        dt = datetime.strptime(date_str, '%a %b %d %H:%M:%S %Y')
        return dt.strftime('%Y-%m-%d %H:%M:%S')
    except (TypeError, ValueError):
        return date_str


def job_output_row(rec, scheduler, scheduler_version):
    """Parse one qacct record's fields into our standard format."""
    return {
        'scheduler': scheduler,
        'scheduler_version': scheduler_version,
        'user': rec.get('owner', ''),
        'group': rec.get('group', ''),
        'account': rec.get('project', rec.get('department', '')),
        'job_id': rec.get('jobnumber', ''),
        'job_name': rec.get('jobname', ''),
        'queue': rec.get('qname', ''),
        'slots': rec.get('slots', ''),  # CPUs/cores
        # qacct doesn't report the memory request. maxvmem and
        # ru_maxrss are memory USED, so they go in mem_used (#25),
        # in MB like the other exporters (#31).
        'mem_req': '',
        'mem_used': (qacct_mem_mb(rec.get('maxvmem'))
                     or qacct_mem_mb(rec.get('ru_maxrss'), 1024)),
        # A job without a parallel environment runs on one host;
        # otherwise the host count isn't in qacct (#25).
        'nodes': '1' if rec.get('granted_pe') in ('NONE', 'undefined') else '',
        'nodelist': rec.get('hostname', ''),
        'submit_time': parse_uge_date(rec.get('qsub_time', '')),
        'start_time': parse_uge_date(rec.get('start_time', '')),
        'end_time': parse_uge_date(rec.get('end_time', '')),
        'exit_status': rec.get('exit_status', ''),
    }


if __name__ == '__main__':
    scheduler = sys.argv[3] if len(sys.argv) > 3 else 'uge'
    scheduler_version = sys.argv[4] if len(sys.argv) > 4 else 'unknown'

    # Read qacct output
    with open(sys.argv[1]) as f:
        records = split_qacct_records(f)

    # Write CSV
    with open(sys.argv[2], 'w', newline='') as csvfile:
        writer = csv.DictWriter(csvfile, fieldnames=FIELDNAMES)
        writer.writeheader()

        for rec in records:
            try:
                writer.writerow(job_output_row(rec, scheduler, scheduler_version))
            except Exception as e:
                print(f"Warning: Error parsing record: {e}", file=sys.stderr)
                continue

    print(f"Parsed {len(records)} job records", file=sys.stderr)
