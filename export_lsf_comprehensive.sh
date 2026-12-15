#!/bin/bash
#
# Comprehensive LSF Job Data Export with User/Group Information
# Compatible with anonymize_cluster_data.sh and all analysis tools
#
# Equivalent to export_with_users.sh for SLURM
#

set -euo pipefail

# Load security libraries
SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
source "${SCRIPT_DIR}/validation.sh"
source "${SCRIPT_DIR}/security_logging.sh"

# Configuration
START_DATE="${1:-$(date -d '1 year ago' '+%Y/%m/%d' 2>/dev/null || date -v-1y '+%Y/%m/%d')}"
END_DATE="${2:-$(date '+%Y/%m/%d')}"
OUTPUT_FILE="lsf_jobs_with_users_$(date +%Y%m%d).csv"

# Validate and sanitize date inputs
if ! START_DATE=$(validate_and_sanitize_date "${START_DATE}" "lsf"); then
    log_validation_failure "date" "${START_DATE}"
    echo "ERROR: Invalid start date format" >&2
    echo "Expected: YYYY/MM/DD (e.g., 2024/01/31)" >&2
    exit 1
fi

if ! END_DATE=$(validate_and_sanitize_date "${END_DATE}" "lsf"); then
    log_validation_failure "date" "${END_DATE}"
    echo "ERROR: Invalid end date format" >&2
    echo "Expected: YYYY/MM/DD (e.g., 2024/12/31)" >&2
    exit 1
fi

echo "================================================================"
echo "LSF Comprehensive Job Data Export"
echo "================================================================"
echo ""
echo "Date range: ${START_DATE} to ${END_DATE}"
echo "Output file: ${OUTPUT_FILE}"
echo ""

# Log export start
log_export_start "LSF" "start=${START_DATE} end=${END_DATE} output=${OUTPUT_FILE}"

# Detect LSF version for metadata column
LSF_VERSION=$(lsid 2>/dev/null | awk '/IBM Spectrum LSF|Platform LSF/{print $NF; exit}' || \
              bhosts -V 2>/dev/null | head -1 || echo "unknown")

# Check if bhist is available
if ! command -v bhist &> /dev/null; then
    echo "ERROR: bhist command not found. Is LSF installed?"
    echo ""
    echo "LSF must be installed and LSF_ENVDIR must be set."
    echo "Try: source /path/to/lsf/conf/profile.lsf"
    exit 1
fi

# Check if bacct is available (better for detailed accounting)
HAVE_BACCT=false
if command -v bacct &> /dev/null; then
    HAVE_BACCT=true
    echo "✓ Found bacct (will use for enhanced accounting data)"
fi

echo "Querying LSF accounting database..."
echo "This may take several minutes for large date ranges..."
echo ""

TEMP_FILE=$(mktemp)
BACCT_FILE=$(mktemp)
trap 'rm -f "$TEMP_FILE" "$BACCT_FILE"' EXIT

# Export with bhist -l for detailed output
# -C specifies time range
# -a includes all users (requires LSF admin privileges)
echo "Running bhist query..."
bhist -C "${START_DATE},${END_DATE}" -l -a > "${TEMP_FILE}" 2>&1 || {
    echo "Warning: bhist -a failed (may need admin privileges)"
    echo "Trying without -a (only your jobs)..."
    bhist -C "${START_DATE},${END_DATE}" -l > "${TEMP_FILE}"
}

if [[ "${VERBOSE:-0}" = "1" ]]; then
    echo "================================================================" >&2
    echo "VERBOSE: Raw bhist output (first 20 lines):" >&2
    head -20 "${TEMP_FILE}" >&2
    echo "  ... ($(wc -l < "${TEMP_FILE}") total lines)" >&2
    echo "================================================================" >&2
fi

# If bacct is available, also query it for more detailed resource usage
if [[ "${HAVE_BACCT}" = true ]]; then
    echo "Running bacct query for resource usage..."
    bacct -C "${START_DATE},${END_DATE}" -l > "${BACCT_FILE}" 2>&1 || {
        echo "Warning: bacct query failed, will use bhist data only"
        HAVE_BACCT=false
    }
fi

echo ""
echo "Parsing LSF output into standardized CSV format..."

# Parse bhist output into CSV
python3 - "${TEMP_FILE}" "${BACCT_FILE}" "${OUTPUT_FILE}" "${HAVE_BACCT}" "lsf" "${LSF_VERSION}" << 'PYTHON_EOF'
import sys
import csv
import re
from datetime import datetime
from collections import defaultdict

import os

temp_file = sys.argv[1]
bacct_file = sys.argv[2] if len(sys.argv) > 2 else None
output_file = sys.argv[3]
have_bacct = sys.argv[4] == 'true' if len(sys.argv) > 4 else False
scheduler = sys.argv[5] if len(sys.argv) > 5 else 'lsf'
scheduler_version = sys.argv[6] if len(sys.argv) > 6 else 'unknown'

VERBOSE = os.environ.get('VERBOSE', '0') == '1'
DEBUG   = os.environ.get('DEBUG',   '0') == '1'

def debug_record(job_id, record, fieldnames):
    empty = [f for f in fieldnames if not record.get(f)]
    filled = [f for f in fieldnames if record.get(f)]
    print(f"DEBUG [{scheduler}] job {job_id}: "
          f"{len(filled)}/{len(fieldnames)} fields populated", file=sys.stderr)
    if empty:
        print(f"  Empty: {', '.join(empty)}", file=sys.stderr)

def field_coverage_summary(records, fieldnames):
    n = len(records)
    if n == 0:
        return
    print(f"\nField coverage ({n} records):", file=sys.stderr)
    for f in fieldnames:
        if f in ('scheduler', 'scheduler_version'):
            continue
        count = sum(1 for r in records if r.get(f))
        pct = count * 100 // n
        flag = ' ← empty' if count == 0 else (' ← partial' if pct < 50 else '')
        print(f"  {f:25s} {pct:3d}%{flag}", file=sys.stderr)

# Read bhist -l output
print("Parsing bhist output...", file=sys.stderr)

with open(temp_file, 'r') as f:
    lines = f.readlines()

# Parse records from bhist (separated by blank lines or "Job <jobid>")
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
        current_record = {}

        # Extract job ID from "Job <12345>, Job Name <jobname>, User <username>"
        job_match = re.search(r'Job <(\d+)>', line)
        if job_match:
            current_record['job_id'] = job_match.group(1)

        user_match = re.search(r'User <([^>]+)>', line)
        if user_match:
            current_record['user'] = user_match.group(1)

        name_match = re.search(r'Job Name <([^>]+)>', line)
        if name_match:
            current_record['job_name'] = name_match.group(1)

        continue

    # Skip empty lines
    if not line.strip():
        continue

    # Parse key: value pairs (lines with colons)
    if ':' in line and not line.startswith(' ' * 20):
        colon_pos = line.find(':')
        if colon_pos > 0 and colon_pos < 40:  # Reasonable key length
            key = line[:colon_pos].strip()
            value = line[colon_pos+1:].strip()

            # Map LSF fields to our standard fields
            if key == 'User':
                current_record['user'] = value.split('<')[1].split('>')[0] if '<' in value else value

            elif key == 'User Group':
                current_record['group'] = value

            elif key == 'Project Name':
                current_record['account'] = value
                # Also use Project Name as QoS identifier
                current_record['qos'] = value

            elif key == 'Service Class':
                # Service Class can be used as QoS (alternative to Project Name)
                if 'qos' not in current_record or not current_record['qos']:
                    current_record['qos'] = value

            elif key == 'Priority':
                # Job priority value
                # Format: usually an integer or float
                priority_match = re.search(r'([\d.]+)', value)
                if priority_match:
                    current_record['priority'] = priority_match.group(1)

            elif key == 'Job Name':
                current_record['job_name'] = value

            elif key == 'Queue':
                current_record['queue'] = value.split('<')[1].split('>')[0] if '<' in value else value

            elif key == 'Command':
                # Store command for reference
                current_record['command'] = value[:100]  # Truncate long commands

            elif key == 'Processors Requested':
                # Extract number of processors REQUESTED
                match = re.search(r'(\d+)\s+(?:Processor|Task|Core)', value)
                if match:
                    current_record['cpus_req'] = match.group(1)
                else:
                    # Try to find any number
                    match = re.search(r'(\d+)', value)
                    if match:
                        current_record['cpus_req'] = match.group(1)

            elif key in ['MAX MEM', 'Memory Utilized']:
                # Maximum memory used — "MAX MEM" (LSF 10.x), "Memory Utilized" (LSF 9.x)
                # Value formats: "44171 MB", "43.1 GB", "44171MB", "44171"
                mem_match = re.match(r'([\d.]+)\s*([KMGT])?B?', value.strip())
                if mem_match:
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
                    current_record['mem_used'] = str(mem_mb)

            elif key == 'CPU time':
                # CPU time in seconds (format: "123.45 sec")
                cpu_match = re.match(r'([\d.]+)', value.strip())
                if cpu_match:
                    current_record['cpu_time_used'] = str(float(cpu_match.group(1)))

            elif 'elapsed time' in key.lower():
                # Walltime/elapsed time
                # Format can be "123.45 sec" or "HH:MM:SS"
                if 'sec' in value:
                    time_match = re.match(r'([\d.]+)', value.strip())
                    if time_match:
                        current_record['walltime_used'] = str(int(float(time_match.group(1))))
                elif ':' in value:
                    # Parse HH:MM:SS format
                    parts = value.strip().split(':')
                    if len(parts) == 3:
                        try:
                            h, m, s = parts
                            seconds = int(h)*3600 + int(m)*60 + float(s)
                            current_record['walltime_used'] = str(int(seconds))
                        except:
                            pass

            elif key == 'Requested Resources':
                # Extract memory and other resource requests
                # Format: rusage[mem=8192,duration=1h] span[hosts=1]

                # Memory
                mem_match = re.search(r'mem=(\d+)', value)
                if mem_match:
                    current_record['mem_req'] = mem_match.group(1)

                # Span/hosts
                hosts_match = re.search(r'hosts=(\d+)', value)
                if hosts_match:
                    current_record['nodes'] = hosts_match.group(1)

                span_match = re.search(r'span\[([^\]]+)\]', value)
                if span_match:
                    current_record['span'] = span_match.group(1)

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
                    current_record['nodelist'] = ','.join(unique_hosts)
                    current_record['nodes'] = str(len(unique_hosts))

            elif key in ['Submitted Time', 'Submit Time',
                         'Started', 'Dispatched',
                         'Completed', 'Finish Time', 'Done']:
                # Parse LSF datetime — field names vary by version:
                #   LSF 9.x: "Submit Time", "Finish Time" or "Done"
                #   LSF 10.x: "Submitted Time", "Completed"
                # Date formats:
                #   "Mon Jan 15 08:00:00 2024"  (weekday + zero-padded day)
                #   "Mon Jan  1 08:00:00 2024"  (weekday + space-padded day)
                #   "Jan 15 08:00:00 2024"      (no weekday)
                #   "Jan  1 08:00:00 2024"      (no weekday, space-padded)
                date_str = value.strip()
                if date_str and date_str not in ('-', 'Not available', 'Unknown'):
                    # Normalise double-space before single-digit day to single space
                    date_str = re.sub(r'\s+', ' ', date_str)
                    iso_time = None
                    for fmt in ['%a %b %d %H:%M:%S %Y', '%b %d %H:%M:%S %Y',
                                '%a %b %d %H:%M %Y',    '%b %d %H:%M %Y',
                                '%Y/%m/%d %H:%M:%S',    '%Y-%m-%d %H:%M:%S']:
                        try:
                            iso_time = datetime.strptime(date_str, fmt).strftime('%Y-%m-%d %H:%M:%S')
                            break
                        except ValueError:
                            continue
                    if iso_time:
                        if key in ('Submitted Time', 'Submit Time'):
                            current_record['submit_time'] = iso_time
                        elif key in ('Started', 'Dispatched'):
                            if 'start_time' not in current_record:
                                current_record['start_time'] = iso_time
                        elif key in ('Completed', 'Finish Time', 'Done'):
                            current_record['end_time'] = iso_time

            elif key == 'Status':
                # Job status: DONE, EXIT, etc.
                current_record['status'] = value

            elif key == 'Exit Code':
                current_record['exit_status'] = value

# Add last record
if current_record and 'job_id' in current_record:
    records.append(current_record)

print(f"Parsed {len(records)} job records from bhist", file=sys.stderr)

# Optionally merge bacct data if available
if have_bacct and bacct_file:
    print("Parsing bacct output for enhanced resource data...", file=sys.stderr)
    # TODO: Parse bacct output and merge with bhist records
    # bacct has more detailed resource usage info

# Write CSV with standardized columns
fieldnames = [
    'scheduler', 'scheduler_version',
    'user', 'group', 'account', 'job_id', 'job_name', 'queue',
    'cpus_req', 'mem_req', 'nodes', 'nodelist', 'submit_time',
    'start_time', 'end_time', 'exit_status', 'status',
    'mem_used', 'cpu_time_used', 'walltime_used',
    'qos', 'priority'
]

output_records = []
sparse_count = 0
for rec in records:
    # Ensure all fields exist with defaults
    row = {k: rec.get(k, '') for k in fieldnames}
    row['scheduler'] = scheduler
    row['scheduler_version'] = scheduler_version

    # Values the scheduler didn't report stay blank (#25).

    # Warn if key timing fields are all empty — likely an unrecognised bhist format
    if not row['submit_time'] and not row['start_time'] and not row['end_time']:
        sparse_count += 1

    if DEBUG:
        debug_record(row['job_id'], row, fieldnames)

    output_records.append(row)

if sparse_count:
    print(f"Warning: {sparse_count}/{len(output_records)} records have no time fields — "
          "bhist field names may differ from expected. Check scheduler version.",
          file=sys.stderr)

with open(output_file, 'w', newline='') as csvfile:
    writer = csv.DictWriter(csvfile, fieldnames=fieldnames)
    writer.writeheader()
    writer.writerows(output_records)

field_coverage_summary(output_records, fieldnames)
print(f"Wrote {len(output_records)} records to {output_file}", file=sys.stderr)

# Print statistics
print("\n" + "="*80, file=sys.stderr)
print("EXPORT STATISTICS", file=sys.stderr)
print("="*80, file=sys.stderr)

unique_users = len(set(r['user'] for r in output_records if r['user']))
unique_groups = len(set(r['group'] for r in output_records if r['group']))
unique_queues = len(set(r['queue'] for r in output_records if r['queue']))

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
PYTHON_EOF

echo ""
echo "================================================================"
echo "EXPORT COMPLETE"
echo "================================================================"
echo ""
echo "Output file: ${OUTPUT_FILE}"
echo ""
echo "File details:"
ls -lh "${OUTPUT_FILE}"
echo ""
echo "First few records:"
head -5 "${OUTPUT_FILE}"
echo ""
echo "================================================================"
echo "NEXT STEPS"
echo "================================================================"
echo ""
echo "1. Verify the export looks correct:"
echo "   head -20 ${OUTPUT_FILE}"
echo "   tail -20 ${OUTPUT_FILE}"
echo ""
echo "2. Check statistics:"
echo "   wc -l ${OUTPUT_FILE}"
echo "   cut -d, -f1 ${OUTPUT_FILE} | sort -u | wc -l  # Unique users"
echo ""
echo "3. Anonymize the data:"
echo "   ./anonymize_cluster_data.sh \\"
echo "     ${OUTPUT_FILE} \\"
echo "     lsf_jobs_anonymized.csv \\"
echo "     lsf_mapping_secure.txt"
echo ""
echo "4. Secure the mapping file:"
echo "   chmod 600 lsf_mapping_secure.txt"
echo "   sudo mv lsf_mapping_secure.txt /root/secure/"
echo ""
echo "5. Run analysis:"
echo "   python3 analyze_concurrent_load.py"
echo "   python3 analyze_submission_abandonment_events.py"
echo ""
echo "================================================================"
echo ""
