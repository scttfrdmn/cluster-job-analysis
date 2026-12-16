#!/bin/bash
#
# Comprehensive UGE/SGE/OGE Job Data Export with User/Group Information
# Compatible with anonymize_cluster_data.sh and all analysis tools
#
# Equivalent to export_with_users.sh for SLURM
#
# Supports: Univa Grid Engine (UGE), Sun Grid Engine (SGE), Open Grid Engine (OGE)
#
# NOTE: Parallel Environment (PE) job handling:
#  - PE name captured in 'pe_name' field (e.g., "mpi", "smp", "openmpi")
#  - Node count estimated for large PE jobs (slots >= 48 cores)
#  - qacct limitation: only shows one hostname for multi-node PE jobs
#

set -euo pipefail

# Load security libraries
SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
source "${SCRIPT_DIR}/validation.sh"
source "${SCRIPT_DIR}/security_logging.sh"

# Configuration
START_DATE="${1:-01/01/$(date -d '1 year ago' +%Y 2>/dev/null || date -v-1y +%Y)}"
END_DATE="${2:-$(date +%m/%d/%Y)}"
OUTPUT_FILE="uge_jobs_with_users_$(date +%Y%m%d).csv"

# Validate and sanitize date inputs
if ! START_DATE=$(validate_and_sanitize_date "${START_DATE}" "uge"); then
    log_validation_failure "date" "${START_DATE}"
    echo "ERROR: Invalid start date format" >&2
    echo "Expected: MM/DD/YYYY (e.g., 01/31/2024)" >&2
    exit 1
fi

if ! END_DATE=$(validate_and_sanitize_date "${END_DATE}" "uge"); then
    log_validation_failure "date" "${END_DATE}"
    echo "ERROR: Invalid end date format" >&2
    echo "Expected: MM/DD/YYYY (e.g., 12/31/2024)" >&2
    exit 1
fi

echo "================================================================"
echo "UGE/SGE Comprehensive Job Data Export"
echo "================================================================"
echo ""
echo "Date range: ${START_DATE} to ${END_DATE}"
echo "Output file: ${OUTPUT_FILE}"
echo ""

# Log export start
log_export_start "UGE" "start=${START_DATE} end=${END_DATE} output=${OUTPUT_FILE}"

# Check if qacct is available
if ! command -v qacct &> /dev/null; then
    echo "ERROR: qacct command not found. Is UGE/SGE installed?"
    echo ""
    echo "Grid Engine must be installed and SGE_ROOT must be set."
    echo "Try: source /path/to/sge/default/common/settings.sh"
    exit 1
fi

# Detect GE variant
GE_VARIANT="unknown"
if command -v qconf &> /dev/null; then
    VERSION_OUTPUT=$(qconf -help 2>&1 || qconf -sobjl 2>&1 || echo "")
    if echo "${VERSION_OUTPUT}" | grep -qi "univa"; then
        GE_VARIANT="Univa Grid Engine (UGE)"
    elif echo "${VERSION_OUTPUT}" | grep -qi "open grid"; then
        GE_VARIANT="Open Grid Engine (OGE)"
    elif echo "${VERSION_OUTPUT}" | grep -qi "sun grid"; then
        GE_VARIANT="Sun Grid Engine (SGE)"
    else
        GE_VARIANT="Grid Engine"
    fi
fi

GE_VERSION=$(qconf -help 2>&1 | grep -oE '[0-9]+\.[0-9]+[^ ]*' | head -1 || echo "unknown")
echo "Detected variant: ${GE_VARIANT} (${GE_VERSION})"
echo ""

# Check accounting file access
if [[ -n "${SGE_ROOT}" ]]; then
    ACCT_FILE="${SGE_ROOT}/default/common/accounting"
    if [[ -f "${ACCT_FILE}" ]]; then
        echo "Found accounting file: ${ACCT_FILE}"
    fi
fi

TEMP_FILE=$(mktemp)
PE_CONFIG_FILE=$(mktemp)
trap 'rm -f "$TEMP_FILE" "$PE_CONFIG_FILE"' EXIT

# Query PE configurations for better node count estimation
if command -v qconf &> /dev/null; then
    echo "Querying parallel environment configurations..."
    # Get list of all PEs
    PE_LIST=$(qconf -spl 2>/dev/null || echo "")

    if [[ -n "${PE_LIST}" ]]; then
        # For each PE, get its allocation rule
        echo "pe_name,allocation_rule,slots_per_host" > "${PE_CONFIG_FILE}"

        for pe in ${PE_LIST}; do
            PE_DETAILS=$(qconf -sp "${pe}" 2>/dev/null || echo "")
            if [[ -n "${PE_DETAILS}" ]]; then
                # Extract allocation_rule
                ALLOC_RULE=$(echo "${PE_DETAILS}" | grep "^allocation_rule" | awk '{print $2}')

                # Determine slots per host from allocation rule
                if [[ "${ALLOC_RULE}" =~ ^[0-9]+$ ]]; then
                    # Fixed number = slots per host
                    SLOTS_PER_HOST="${ALLOC_RULE}"
                elif [[ "${ALLOC_RULE}" == "\$pe_slots" ]]; then
                    # All on one host (SMP)
                    SLOTS_PER_HOST="SMP"
                elif [[ "${ALLOC_RULE}" == "\$fill_up" ]]; then
                    SLOTS_PER_HOST="fill_up"
                elif [[ "${ALLOC_RULE}" == "\$round_robin" ]]; then
                    SLOTS_PER_HOST="round_robin"
                else
                    SLOTS_PER_HOST="unknown"
                fi

                echo "${pe},${ALLOC_RULE},${SLOTS_PER_HOST}" >> "${PE_CONFIG_FILE}"
            fi
        done

        NUM_PES=$(tail -n +2 "${PE_CONFIG_FILE}" | wc -l | tr -d ' ')
        echo "Found ${NUM_PES} parallel environments"
    else
        echo "No parallel environments configured or access denied"
    fi
    echo ""
fi

echo "Querying accounting database with qacct..."
echo "This may take several minutes for large date ranges..."
echo ""

# Run qacct
# -b begin_time (MM/DD/YYYY format)
# -e end_time (MM/DD/YYYY format)
# -j for all jobs (optional job ID filter)

qacct -b "${START_DATE}" -e "${END_DATE}" > "${TEMP_FILE}" 2>&1 || {

    echo "ERROR: qacct query failed"
    echo ""
    echo "Common issues:"
    echo "  - SGE_ROOT not set"
    echo "  - Accounting file not readable"
    echo "  - Date format incorrect (should be MM/DD/YYYY)"
    echo ""
    cat "${TEMP_FILE}"
    exit 1
}

echo ""

if [[ "${VERBOSE:-0}" = "1" ]]; then
    echo "================================================================" >&2
    echo "VERBOSE: Raw qacct output (first 30 lines):" >&2
    head -30 "${TEMP_FILE}" >&2
    echo "  ... ($(wc -l < "${TEMP_FILE}") total lines)" >&2
    echo "================================================================" >&2
fi

echo "Parsing qacct output into standardized CSV format..."

# Parse qacct output into CSV
python3 -I - "${TEMP_FILE}" "${PE_CONFIG_FILE}" "${OUTPUT_FILE}" "uge" "${GE_VARIANT}" "${GE_VERSION}" << 'PYTHON_EOF'
import csv
import os
import re
import sys
from datetime import datetime

temp_file = sys.argv[1]
pe_config_file = sys.argv[2]
output_file = sys.argv[3]
scheduler = sys.argv[4] if len(sys.argv) > 4 else 'uge'
scheduler_version = f"{sys.argv[5]} {sys.argv[6]}".strip() if len(sys.argv) > 6 else 'unknown'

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
                except Exception:
                    pass

            elif key in ('wallclock', 'ru_wallclock'):
                # Walltime used (in seconds) — field is ru_wallclock in standard qacct output
                try:
                    current_record['walltime_used'] = str(int(float(value)))
                except Exception:
                    pass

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
                except Exception:
                    pass

            elif key == 'start_time':
                try:
                    for fmt in ['%a %b %d %H:%M:%S %Y', '%m/%d/%Y %H:%M:%S']:
                        try:
                            dt = datetime.strptime(value, fmt)
                            current_record['start_time'] = dt.strftime('%Y-%m-%d %H:%M:%S')
                            break
                        except ValueError:
                            continue
                except Exception:
                    pass

            elif key == 'end_time':
                try:
                    for fmt in ['%a %b %d %H:%M:%S %Y', '%m/%d/%Y %H:%M:%S']:
                        try:
                            dt = datetime.strptime(value, fmt)
                            current_record['end_time'] = dt.strftime('%Y-%m-%d %H:%M:%S')
                            break
                        except ValueError:
                            continue
                except Exception:
                    pass

            elif key == 'failed':
                # Exit status (0 = success, non-zero = failure)
                current_record['exit_status'] = value

            elif key == 'exit_status':
                current_record['exit_status'] = value

# Add last record
if current_record and 'job_number' in current_record:
    records.append(current_record)

# Post-process records to work out node counts for PE jobs.
# 'nodes' is set only when it is known. When the layout can't be known, the
# old heuristic (24 cores per node) goes in 'nodes_estimated' instead (#25).
ASSUMED_CORES_PER_NODE = 24


def estimate_nodes(slots):
    return str(max(1, (slots + ASSUMED_CORES_PER_NODE - 1) // ASSUMED_CORES_PER_NODE))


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
        debug_record(row['job_id'], row, fieldnames)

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
echo "     uge_jobs_anonymized.csv \\"
echo "     uge_mapping_secure.txt"
echo ""
echo "4. Secure the mapping file:"
echo "   chmod 600 uge_mapping_secure.txt"
echo "   sudo mv uge_mapping_secure.txt /root/secure/"
echo ""
echo "5. Run analysis:"
echo "   python3 analyze_concurrent_load.py"
echo "   python3 analyze_submission_abandonment_events.py"
echo ""
echo "================================================================"
echo ""
