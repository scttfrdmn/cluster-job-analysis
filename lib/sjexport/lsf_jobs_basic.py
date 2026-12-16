"""LSF job history, basic exporter: parse bhist -l output into a job CSV."""

import csv
import re
import sys

from sjexport.lsf_jobs import lsf_mem_mb, parse_lsf_date

FIELDNAMES = [
    'user', 'group', 'account', 'job_id', 'job_name', 'queue',
    'cpus', 'mem_req', 'nodes', 'nodelist', 'submit_time',
    'start_time', 'end_time', 'mem_used', 'exit_status', 'status'
]


def apply_bhist_field(record, key, value):
    """Map one bhist -l field onto the record's columns."""
    # Map LSF fields to our standard fields
    if key == 'User':
        record['user'] = value.split('<')[1].split('>')[0] if '<' in value else value
    elif key == 'User Group':
        record['group'] = value
    elif key == 'Project Name':
        record['account'] = value
    elif key == 'Job Name':
        record['job_name'] = value
    elif key == 'Queue':
        record['queue'] = value.split('<')[1].split('>')[0] if '<' in value else value
    elif key in ['MAX MEM', 'Memory Utilized']:
        mem_mb = lsf_mem_mb(value)
        if mem_mb:
            record['mem_used'] = mem_mb
    elif key == 'Processors Requested':
        match = re.search(r'(\d+)', value)
        record['cpus'] = match.group(1) if match else '1'
    elif key == 'Requested Resources':
        # Extract memory if present
        mem_match = re.search(r'rusage\[mem=(\d+)\]', value)
        if mem_match:
            record['mem_req'] = mem_match.group(1)
    elif key == 'Execution Home':
        pass  # Not needed
    elif key == 'Execution Hosts':
        # Extract hostnames
        hosts = re.findall(r'<([^>]+)>', value)
        if hosts:
            record['nodelist'] = ','.join(hosts)
            record['nodes'] = str(len(set(hosts)))
    elif key == 'Submitted from host':
        pass  # Not needed
    elif key in ['Submitted Time', 'Submit Time',
                 'Started', 'Dispatched',
                 'Completed', 'Finish Time', 'Done']:
        iso_time = parse_lsf_date(value)
        if iso_time:
            if key in ('Submitted Time', 'Submit Time'):
                record['submit_time'] = iso_time
            elif key in ('Started', 'Dispatched'):
                record['start_time'] = iso_time
            elif key in ('Completed', 'Finish Time', 'Done'):
                record['end_time'] = iso_time


def parse_bhist_records(lines):
    """Parse bhist -l output lines into one record dict per "Job <jobid>" block."""
    records = []
    current_record = {}

    for line in lines:
        line = line.rstrip()

        # New job record
        if line.startswith('Job <'):
            if current_record:
                records.append(current_record)
            current_record = {}
            # Extract job ID
            match = re.search(r'Job <(\d+)>', line)
            if match:
                current_record['job_id'] = match.group(1)
            continue

        # Parse key: value pairs
        if ':' in line and not line.startswith(' ' * 20):
            # Find first colon
            colon_pos = line.find(':')
            if colon_pos > 0:
                key = line[:colon_pos].strip()
                value = line[colon_pos+1:].strip()
                apply_bhist_field(current_record, key, value)

    # Add last record
    if current_record:
        records.append(current_record)
    return records


def job_output_row(rec):
    """Turn a parsed record into a CSV row with every column in FIELDNAMES."""
    # Ensure all fields exist
    row = {k: rec.get(k, '') for k in FIELDNAMES}
    # Set defaults
    if not row['cpus']:
        row['cpus'] = '1'
    if not row['nodes']:
        row['nodes'] = '1'
    return row


if __name__ == '__main__':
    # Read bhist -l output
    with open(sys.argv[1]) as f:
        records = parse_bhist_records(f)

    # Write CSV
    with open(sys.argv[2], 'w', newline='') as csvfile:
        writer = csv.DictWriter(csvfile, fieldnames=FIELDNAMES)
        writer.writeheader()

        for rec in records:
            writer.writerow(job_output_row(rec))

    print(f"Parsed {len(records)} job records", file=sys.stderr)
