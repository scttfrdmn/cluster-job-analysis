#!/bin/bash
#
# Export UGE/SGE/OGE Job Data with User/Group Information
# Compatible with anonymize_cluster_data.sh
#
# UGE = Univa Grid Engine
# SGE = Sun Grid Engine
# OGE = Open Grid Engine
#

set -euo pipefail

# Configuration
START_DATE="${1:-01/01/2024}"  # MM/DD/YYYY format for qacct
END_DATE="${2:-$(date +%m/%d/%Y)}"
OUTPUT_FILE="uge_jobs_with_users_$(date +%Y%m%d).csv"

echo "Exporting UGE/SGE job data with user/group information..."
echo "Date range: ${START_DATE} to ${END_DATE}"
echo "Output file: ${OUTPUT_FILE}"
echo ""

# Check if qacct is available
if ! command -v qacct &> /dev/null; then
    echo "ERROR: qacct command not found. Is UGE/SGE installed?"
    exit 1
fi

echo "Querying accounting database (this may take several minutes)..."

# Export using qacct
# Format: qacct -j -b start_time -e end_time
# Output is text format, we'll parse it into CSV

TEMP_FILE=$(mktemp)
trap 'rm -f "$TEMP_FILE"' EXIT

qacct -b "${START_DATE}" -e "${END_DATE}" > "${TEMP_FILE}"

echo "Parsing accounting data into CSV format..."

UGE_VERSION=$(qconf -help 2>&1 | grep -oE '[0-9]+\.[0-9]+[^ ]*' | head -1 || echo "unknown")

# Parse qacct output into CSV
python3 -I - "${TEMP_FILE}" "${OUTPUT_FILE}" "uge" "${UGE_VERSION}" << 'PYTHON_EOF'
import csv
import re
import sys
from datetime import datetime

# BEGIN qacct_mem_mb: keep identical in export_uge_comprehensive.sh and
# export_uge_data.sh (a test checks this).
QACCT_MEM_RE = re.compile(r'^(\d+(?:\.\d+)?)([KMGTP]?)B?$', re.IGNORECASE)
QACCT_MEM_MULTIPLIERS = {'': 1, 'K': 1024, 'M': 1024 ** 2, 'G': 1024 ** 3,
                         'T': 1024 ** 4, 'P': 1024 ** 5}


def qacct_mem_mb(value, unit_bytes=1):
    """Convert a qacct memory value to whole MB (MiB), or '' if not reported.

    qacct prints memory with a 1024-based suffix: '2.479G' (SGE, OGS, Univa
    and Altair Grid Engine) or '2.479GB' (Son of Grid Engine). Values below
    1 KiB have no suffix, and some builds print every value as a plain
    number, so a plain number is a count of unit_bytes: 1 for maxvmem, which
    is in bytes, and 1024 for ru_maxrss, which is getrusage's KB. Son of Grid
    Engine prints ru_maxrss with the same suffixes without converting it from
    KB, so its '7.004KB' is 7.004 * 1024 KB; multiplying by unit_bytes
    covers that too. Zero means the value wasn't collected, so it is blank,
    as is anything that can't be read.
    """
    match = QACCT_MEM_RE.match((value or '').strip())
    if not match:
        return ''
    size = float(match.group(1)) * QACCT_MEM_MULTIPLIERS[match.group(2).upper()] * unit_bytes
    if size <= 0:
        return ''
    return str(int(size / (1024 * 1024)))
# END qacct_mem_mb


scheduler = sys.argv[3] if len(sys.argv) > 3 else 'uge'
scheduler_version = sys.argv[4] if len(sys.argv) > 4 else 'unknown'

# Read qacct output
with open(sys.argv[1]) as f:
    lines = f.readlines()

# Parse records (separated by ============)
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

# Write CSV
fieldnames = [
    'scheduler', 'scheduler_version',
    'user', 'group', 'account', 'job_id', 'job_name', 'queue',
    'slots', 'mem_req', 'nodes', 'nodelist', 'submit_time',
    'start_time', 'end_time', 'exit_status', 'mem_used'
]

with open(sys.argv[2], 'w', newline='') as csvfile:
    writer = csv.DictWriter(csvfile, fieldnames=fieldnames)
    writer.writeheader()

    for rec in records:
        # Parse UGE fields into our standard format
        try:
            # Convert UGE date format to ISO
            def parse_uge_date(date_str):
                if not date_str or date_str == '-':
                    return ''
                # UGE format: "Mon Jan  1 00:00:00 2024"
                try:
                    dt = datetime.strptime(date_str, '%a %b %d %H:%M:%S %Y')
                    return dt.strftime('%Y-%m-%d %H:%M:%S')
                except Exception:
                    return date_str

            row = {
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
            writer.writerow(row)
        except Exception as e:
            print(f"Warning: Error parsing record: {e}", file=sys.stderr)
            continue

print(f"Parsed {len(records)} job records", file=sys.stderr)
PYTHON_EOF

echo ""
echo "Export complete!"
echo ""
echo "Statistics:"
echo "  Total records: $(tail -n +2 "${OUTPUT_FILE}" | wc -l)"
echo "  Output file: ${OUTPUT_FILE}"
echo ""
echo "Next steps:"
echo "  1. Verify the export:"
echo "     head ${OUTPUT_FILE}"
echo ""
echo "  2. Run anonymization:"
echo "     ./anonymize_cluster_data.sh ${OUTPUT_FILE} uge_jobs_anonymized.csv mapping_secure.txt"
echo ""
echo "  3. Secure the mapping file:"
echo "     chmod 600 mapping_secure.txt"
echo "     sudo mv mapping_secure.txt /root/secure/"
echo ""
