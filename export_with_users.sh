#!/bin/bash
#
# Export SLURM job data WITH user/group information
# Compatible with anonymize_cluster_data.sh and all analysis tools
#
# Usage: ./export_with_users.sh [START_DATE] [END_DATE]
#   START_DATE: YYYY-MM-DD (default: 1 year ago)
#   END_DATE:   YYYY-MM-DD (default: today)
#
# Examples:
#   ./export_with_users.sh                        # Last year
#   ./export_with_users.sh 2024-01-01 2024-12-31 # Full year 2024
#   ./export_with_users.sh 2024-10-01 2024-10-31 # October 2024
#

set -euo pipefail

# Load security libraries
SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
source "${SCRIPT_DIR}/validation.sh"
source "${SCRIPT_DIR}/security_logging.sh"
# shellcheck source=lib/common.sh
source "${SCRIPT_DIR}/lib/common.sh"

# Date range configuration (command-line arguments or defaults)
START_DATE="${1:-$(date -d '1 year ago' '+%Y-%m-%d' 2>/dev/null || date -v-1y '+%Y-%m-%d')}"
END_DATE="${2:-$(date '+%Y-%m-%d')}"

# Validate and sanitize date inputs
if ! START_DATE=$(validate_and_sanitize_date "${START_DATE}" "slurm"); then
    log_validation_failure "date" "${START_DATE}"
    echo "ERROR: Invalid start date format" >&2
    echo "Expected: YYYY-MM-DD (e.g., 2024-01-31)" >&2
    exit 1
fi

if ! END_DATE=$(validate_and_sanitize_date "${END_DATE}" "slurm"); then
    log_validation_failure "date" "${END_DATE}"
    echo "ERROR: Invalid end date format" >&2
    echo "Expected: YYYY-MM-DD (e.g., 2024-12-31)" >&2
    exit 1
fi

# Output filename with timestamp
OUTPUT_FILE="slurm_jobs_with_users_$(date +%Y%m%d).csv"
TEMP_FILE=$(mktemp)
SQUEUE_FILE=$(mktemp)
trap 'rm -f "${TEMP_FILE}" "${SQUEUE_FILE}"' EXIT

echo "================================================================"
echo "SLURM Job Data Export with User Information"
echo "================================================================"
echo ""
echo "Date range: ${START_DATE} to ${END_DATE}"
echo "Output file: ${OUTPUT_FILE}"
echo ""

# Log export start
log_export_start "SLURM" "start=${START_DATE} end=${END_DATE} output=${OUTPUT_FILE}"

# Detect SLURM version for metadata column
SLURM_VERSION=$(sinfo --version 2>/dev/null | awk '{print $NF}' || echo "unknown")
echo "Detected SLURM version: ${SLURM_VERSION}"

# Runaway check (#26): snapshot the jobs the controller knows about BEFORE
# querying accounting, so that only jobs which started before the snapshot
# are judged. This is read-only; the exporter never calls sacctmgr.
RUNAWAY_SNAPSHOT=""
RUNAWAY_NOTE=""
SNAPSHOT_TIME=$(date '+%Y-%m-%dT%H:%M:%S')
if ! squeue --all --array --noheader --format='%A|%V' > "${SQUEUE_FILE}" 2>/dev/null; then
    RUNAWAY_NOTE="squeue failed or is not available"
elif ! SLURM_CONFIG=$(scontrol show config 2>/dev/null); then
    RUNAWAY_NOTE="could not read PrivateData from scontrol show config"
else
    PRIVATE_DATA=$(awk -F'= *' '/^PrivateData /{print $2}' <<< "${SLURM_CONFIG}")
    SLURM_USER=$(awk -F'= *' '/^SlurmUser /{print $2}' <<< "${SLURM_CONFIG}")
    SLURM_USER="${SLURM_USER%%(*}"
    CURRENT_USER=$(id -un)
    CURRENT_UID=$(id -u)
    if [[ ",${PRIVATE_DATA}," == *",jobs,"* ]] && [[ "${CURRENT_UID}" != "0" ]] \
        && [[ "${CURRENT_USER}" != "${SLURM_USER}" ]]; then
        RUNAWAY_NOTE="PrivateData=jobs hides other users' jobs from squeue"
    else
        RUNAWAY_SNAPSHOT="${SQUEUE_FILE}"
    fi
fi

# Export with sacct (pipe-separated output). Job rows and their step rows are
# both requested: memory use is recorded on the steps (#19).
echo "Querying SLURM accounting database..."
sacct -a \
  --format=User,Group,Account,JobID,JobIDRaw,JobName,ReqCPUS,ReqMem,NNodes,NodeList,Submit,Eligible,Start,End,ExitCode,State,Reason,MaxRSS,TRESUsageInTot,TotalCPU,Elapsed,TimelimitRaw,AllocCPUS,Partition,QOS,Priority,Reservation,AllocTRES,ReqTRES \
  --starttime "${START_DATE}" \
  --endtime "${END_DATE}" \
  --parsable2 \
  > "${TEMP_FILE}"

if [[ "${VERBOSE:-0}" = "1" ]]; then
    echo "================================================================" >&2
    echo "VERBOSE: Raw sacct output (first 5 lines):" >&2
    head -5 "${TEMP_FILE}" >&2
    echo "  ... ($(wc -l < "${TEMP_FILE}") total lines)" >&2
    echo "================================================================" >&2
fi

echo "Converting to standardized CSV format..."

# Convert pipe-separated sacct output to standardized comma-separated CSV
sje_python slurm_jobs "${TEMP_FILE}" "${OUTPUT_FILE}" "slurm" "${SLURM_VERSION}" "${RUNAWAY_SNAPSHOT}" "${SNAPSHOT_TIME}" "${RUNAWAY_NOTE}"

echo ""
echo "================================================================"
echo "Export complete!"
echo "================================================================"
echo ""

# Calculate statistics and log completion
TOTAL_JOBS=$(tail -n +2 "${OUTPUT_FILE}" | wc -l | tr -d ' ')
log_export_complete "SLURM" "${TOTAL_JOBS}" "${OUTPUT_FILE}"

# Generate integrity checksum
generate_checksum "${OUTPUT_FILE}"

echo "Statistics:"
echo "  Output file: ${OUTPUT_FILE}"
echo "  Total jobs: ${TOTAL_JOBS}"
echo ""
echo "Next steps:"
echo "  1. Verify the export looks correct:"
echo "     head ${OUTPUT_FILE}"
echo ""
echo "  2. Run anonymization:"
echo "     ./anonymize_cluster_data.sh ${OUTPUT_FILE} slurm_anonymized.csv mapping_secure.txt"
echo ""
echo "  3. Secure the mapping file:"
echo "     chmod 600 mapping_secure.txt"
echo ""
