"""LSF job history: parse bhist -l (and bacct) output into the standard job CSV."""

import csv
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
    'start_time', 'end_time', 'exit_status', 'status',
    'mem_used', 'cpu_time_used', 'walltime_used',
    'qos', 'priority'
]

# Date field names vary by version:
#   LSF 9.x: "Submit Time", "Finish Time" or "Done"
#   LSF 10.x: "Submitted Time", "Completed"
SUBMIT_TIME_KEYS = ('Submitted Time', 'Submit Time')
START_TIME_KEYS = ('Started', 'Dispatched')
END_TIME_KEYS = ('Completed', 'Finish Time', 'Done')
TIME_KEYS = SUBMIT_TIME_KEYS + START_TIME_KEYS + END_TIME_KEYS

# Date formats:
#   "Mon Jan 15 08:00:00 2024"  (weekday + zero-padded day)
#   "Mon Jan  1 08:00:00 2024"  (weekday + space-padded day)
#   "Jan 15 08:00:00 2024"      (no weekday)
#   "Jan  1 08:00:00 2024"      (no weekday, space-padded)
LSF_DATE_FORMATS = ['%a %b %d %H:%M:%S %Y', '%b %d %H:%M:%S %Y',
                    '%a %b %d %H:%M %Y',    '%b %d %H:%M %Y',
                    '%Y/%m/%d %H:%M:%S',    '%Y-%m-%d %H:%M:%S']
LSF_NO_DATE = ('-', 'Not available', 'Unknown')


def parse_lsf_date(value):
    """Convert an LSF date to 'YYYY-MM-DD HH:MM:SS', or '' if it isn't one."""
    date_str = value.strip()
    if not date_str or date_str in LSF_NO_DATE:
        return ''
    # Normalise double-space before single-digit day to single space
    date_str = re.sub(r'\s+', ' ', date_str)
    for fmt in LSF_DATE_FORMATS:
        try:
            return datetime.strptime(date_str, fmt).strftime('%Y-%m-%d %H:%M:%S')
        except ValueError:
            continue
    return ''


def lsf_mem_mb(value):
    """Convert an LSF memory value to whole MB, or '' if it has no number.

    "MAX MEM" (LSF 10.x) and "Memory Utilized" (LSF 9.x) look like
    "44171 MB", "43.1 GB", "44171MB" or "44171". No unit means MB.
    """
    mem_match = re.match(r'([\d.]+)\s*([KMGT])?B?', value.strip())
    if not mem_match:
        return ''
    mem_value = float(mem_match.group(1))
    mem_unit = mem_match.group(2) if mem_match.group(2) else 'M'
    if mem_unit == 'G':
        mem_mb = int(mem_value * 1024)
    elif mem_unit == 'K':
        mem_mb = int(mem_value / 1024)
    elif mem_unit == 'T':
        mem_mb = int(mem_value * 1024 * 1024)
    else:  # M or no unit
        mem_mb = int(mem_value)
    return str(mem_mb)


def lsf_elapsed_seconds(value):
    """Convert an elapsed time ("123.45 sec" or "HH:MM:SS") to whole seconds, or ''."""
    if 'sec' in value:
        time_match = re.match(r'([\d.]+)', value.strip())
        if time_match:
            return str(int(float(time_match.group(1))))
    elif ':' in value:
        # Parse HH:MM:SS format
        parts = value.strip().split(':')
        if len(parts) == 3:
            try:
                h, m, s = parts
                seconds = int(h)*3600 + int(m)*60 + float(s)
                return str(int(seconds))
            except (TypeError, ValueError, OverflowError, OSError):
                pass  # not a number or time: leave the field blank
    return ''


def parse_job_header(line):
    """Start a record from a "Job <12345>, Job Name <jobname>, User <username>" line."""
    record = {}
    job_match = re.search(r'Job <(\d+)>', line)
    if job_match:
        record['job_id'] = job_match.group(1)

    user_match = re.search(r'User <([^>]+)>', line)
    if user_match:
        record['user'] = user_match.group(1)

    name_match = re.search(r'Job Name <([^>]+)>', line)
    if name_match:
        record['job_name'] = name_match.group(1)
    return record


def split_bhist_field(line):
    """Split a "Key: value" line into (key, value), or return None.

    Lines indented 20 or more spaces are continuations, and a colon further
    than 40 characters in is part of a value, not the end of a key.
    """
    if ':' in line and not line.startswith(' ' * 20):
        colon_pos = line.find(':')
        if colon_pos > 0 and colon_pos < 40:  # Reasonable key length
            return line[:colon_pos].strip(), line[colon_pos+1:].strip()
    return None


def apply_bhist_field(record, key, value):
    """Map one bhist -l field onto the record's standard fields."""
    if key == 'User':
        record['user'] = value.split('<')[1].split('>')[0] if '<' in value else value

    elif key == 'User Group':
        record['group'] = value

    elif key == 'Project Name':
        record['account'] = value
        # Also use Project Name as QoS identifier
        record['qos'] = value

    elif key == 'Service Class':
        # Service Class can be used as QoS (alternative to Project Name)
        if 'qos' not in record or not record['qos']:
            record['qos'] = value

    elif key == 'Priority':
        # Job priority value
        # Format: usually an integer or float
        priority_match = re.search(r'([\d.]+)', value)
        if priority_match:
            record['priority'] = priority_match.group(1)

    elif key == 'Job Name':
        record['job_name'] = value

    elif key == 'Queue':
        record['queue'] = value.split('<')[1].split('>')[0] if '<' in value else value

    elif key == 'Command':
        # Store command for reference
        record['command'] = value[:100]  # Truncate long commands

    elif key == 'Processors Requested':
        # Extract number of processors REQUESTED
        match = re.search(r'(\d+)\s+(?:Processor|Task|Core)', value)
        if match:
            record['cpus_req'] = match.group(1)
        else:
            # Try to find any number
            match = re.search(r'(\d+)', value)
            if match:
                record['cpus_req'] = match.group(1)

    elif key in ['MAX MEM', 'Memory Utilized']:
        # Maximum memory used — "MAX MEM" (LSF 10.x), "Memory Utilized" (LSF 9.x)
        mem_mb = lsf_mem_mb(value)
        if mem_mb:
            record['mem_used'] = mem_mb

    elif key == 'CPU time':
        # CPU time in seconds (format: "123.45 sec")
        cpu_match = re.match(r'([\d.]+)', value.strip())
        if cpu_match:
            record['cpu_time_used'] = str(float(cpu_match.group(1)))

    elif 'elapsed time' in key.lower():
        # Walltime/elapsed time
        walltime = lsf_elapsed_seconds(value)
        if walltime:
            record['walltime_used'] = walltime

    elif key == 'Requested Resources':
        # Extract memory and other resource requests
        # Format: rusage[mem=8192,duration=1h] span[hosts=1]

        # Memory
        mem_match = re.search(r'mem=(\d+)', value)
        if mem_match:
            record['mem_req'] = mem_match.group(1)

        # Span/hosts
        hosts_match = re.search(r'hosts=(\d+)', value)
        if hosts_match:
            record['nodes'] = hosts_match.group(1)

        span_match = re.search(r'span\[([^\]]+)\]', value)
        if span_match:
            record['span'] = span_match.group(1)

    elif key == 'Execution Home':
        pass  # Not needed for analysis

    elif key == 'Execution CWD':
        pass  # Not needed for analysis

    elif key == 'Execution Hosts':
        # Extract hostnames from format like: <host1>*4 <host2>*2
        hosts = re.findall(r'<([^>]+)>', value)
        if hosts:
            # Get unique hostnames
            unique_hosts = list(set(hosts))
            record['nodelist'] = ','.join(unique_hosts)
            record['nodes'] = str(len(unique_hosts))

    elif key in TIME_KEYS:
        iso_time = parse_lsf_date(value)
        if iso_time:
            if key in SUBMIT_TIME_KEYS:
                record['submit_time'] = iso_time
            elif key in START_TIME_KEYS:
                if 'start_time' not in record:
                    record['start_time'] = iso_time
            elif key in END_TIME_KEYS:
                record['end_time'] = iso_time

    elif key == 'Status':
        # Job status: DONE, EXIT, etc.
        record['status'] = value

    elif key == 'Exit Code':
        record['exit_status'] = value


def parse_bhist_records(lines):
    """Parse bhist -l output lines into one record dict per job with a job ID."""
    # Records are separated by blank lines or "Job <jobid>"
    records = []
    current_record = {}
    in_summary = False

    for line in lines:
        line = line.rstrip()

        # Skip header/summary lines
        if 'Summary of time in seconds' in line or 'SUMMARY' in line:
            in_summary = True
            continue
        if in_summary and line.startswith('---'):
            in_summary = False
            continue
        if in_summary:
            continue

        # New job record
        if line.startswith('Job <'):
            if current_record and 'job_id' in current_record:
                records.append(current_record)
            current_record = parse_job_header(line)
            continue

        # Skip empty lines
        if not line.strip():
            continue

        # Parse key: value pairs (lines with colons)
        field = split_bhist_field(line)
        if field:
            apply_bhist_field(current_record, *field)

    # Add last record
    if current_record and 'job_id' in current_record:
        records.append(current_record)
    return records


def job_output_row(rec, scheduler, scheduler_version):
    """Turn a parsed record into a CSV row with every column in FIELDNAMES."""
    # Ensure all fields exist with defaults
    row = {k: rec.get(k, '') for k in FIELDNAMES}
    row['scheduler'] = scheduler
    row['scheduler_version'] = scheduler_version
    # Values the scheduler didn't report stay blank (#25).
    return row


if __name__ == '__main__':
    temp_file = sys.argv[1]
    bacct_file = sys.argv[2] if len(sys.argv) > 2 else None
    output_file = sys.argv[3]
    have_bacct = sys.argv[4] == 'true' if len(sys.argv) > 4 else False
    scheduler = sys.argv[5] if len(sys.argv) > 5 else 'lsf'
    scheduler_version = sys.argv[6] if len(sys.argv) > 6 else 'unknown'

    # Read bhist -l output
    print("Parsing bhist output...", file=sys.stderr)

    with open(temp_file) as f:
        records = parse_bhist_records(f)

    print(f"Parsed {len(records)} job records from bhist", file=sys.stderr)

    # Optionally merge bacct data if available
    if have_bacct and bacct_file:
        print("Parsing bacct output for enhanced resource data...", file=sys.stderr)
        # TODO: Parse bacct output and merge with bhist records
        # bacct has more detailed resource usage info

    output_records = []
    sparse_count = 0
    for rec in records:
        row = job_output_row(rec, scheduler, scheduler_version)

        # Warn if key timing fields are all empty — likely an unrecognised bhist format
        if not row['submit_time'] and not row['start_time'] and not row['end_time']:
            sparse_count += 1

        if DEBUG:
            debug_record(scheduler, row['job_id'], row, FIELDNAMES)

        output_records.append(row)

    if sparse_count:
        print(f"Warning: {sparse_count}/{len(output_records)} records have no time fields — "
              "bhist field names may differ from expected. Check scheduler version.",
              file=sys.stderr)

    # Write CSV with standardized columns
    with open(output_file, 'w', newline='') as csvfile:
        writer = csv.DictWriter(csvfile, fieldnames=FIELDNAMES)
        writer.writeheader()
        writer.writerows(output_records)

    field_coverage_summary(output_records, FIELDNAMES)
    print(f"Wrote {len(output_records)} records to {output_file}", file=sys.stderr)

    # Print statistics
    print("\n" + "="*80, file=sys.stderr)
    print("EXPORT STATISTICS", file=sys.stderr)
    print("="*80, file=sys.stderr)

    unique_users = len({r['user'] for r in output_records if r['user']})
    unique_groups = len({r['group'] for r in output_records if r['group']})
    unique_queues = len({r['queue'] for r in output_records if r['queue']})

    print(f"\nJobs exported: {len(output_records):,}", file=sys.stderr)
    print(f"Unique users: {unique_users:,}", file=sys.stderr)
    print(f"Unique groups: {unique_groups:,}", file=sys.stderr)
    print(f"Unique queues: {unique_queues:,}", file=sys.stderr)

    # Date range
    dates_with_jobs = [r['submit_time'] for r in output_records if r['submit_time']]
    if dates_with_jobs:
        min_date = min(dates_with_jobs)
        max_date = max(dates_with_jobs)
        print(f"Date range: {min_date[:10]} to {max_date[:10]}", file=sys.stderr)

    print(file=sys.stderr)
