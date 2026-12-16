#!/bin/bash
#
# Export PBS/Torque/PBS Pro Job Data with User/Group Information
# Compatible with anonymize_cluster_data.sh
#
# Works with: PBS Pro, OpenPBS, Torque
#
# Usage: ./export_pbs_data.sh [options] [START_DATE] [END_DATE]
#   Dates as YYYYMMDD (default: one year ago through today)
#   --format csv|json|jsonl, --incremental, --state-file FILE, --reset:
#   see "Output formats and incremental exports" in README.md

set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
# shellcheck source=lib/common.sh
source "${SCRIPT_DIR}/lib/common.sh"

# Date range: the arguments, or one year ago through today
# --format, --incremental, --state-file and --reset, anywhere; the rest are dates
sje_parse_options "$@" || exit 1
set -- ${SJE_ARGS[@]+"${SJE_ARGS[@]}"}
START_DATE=$(sje_date_arg pbs start "${1:-}") || exit 1
END_DATE=$(sje_date_arg pbs end "${2:-}") || exit 1
sje_check_range pbs "${START_DATE}" "${END_DATE}"
OUTPUT_FILE="pbs_jobs_with_users_$(date +%Y%m%d).csv"
log_export_start "PBS" "start=${START_DATE} end=${END_DATE} output=${OUTPUT_FILE}"

echo "Exporting PBS/Torque job data with user/group information..."
echo "Date range: ${START_DATE} to ${END_DATE}"
echo "Output file: ${OUTPUT_FILE}"
echo ""

# Check which PBS command is available
PBS_CMD=""
if command -v tracejob &> /dev/null; then
    PBS_CMD="tracejob"
    echo "Using PBS Pro/OpenPBS (tracejob)"
elif command -v qstat &> /dev/null; then
    PBS_CMD="qstat"
    echo "Using PBS/Torque (qstat)"
else
    echo "ERROR: No PBS commands found (tracejob, qstat)"
    exit 1
fi

echo "Reading accounting logs..."

# PBS/Torque accounting logs are typically in /var/spool/pbs/server_priv/accounting/
# PBS Pro logs are in /var/spool/pbs/server_logs/

# PBS_ACCT_DIR (if set) overrides the default locations.
ACCT_DIR="${PBS_ACCT_DIR:-/var/spool/pbs/server_priv/accounting}"
if [[ ! -d "${ACCT_DIR}" ]]; then
    ACCT_DIR="/var/spool/pbs/server_logs"
fi

if [[ ! -d "${ACCT_DIR}" ]]; then
    echo "ERROR: Cannot find PBS accounting directory"
    echo "Tried: /var/spool/pbs/server_priv/accounting"
    echo "       /var/spool/pbs/server_logs"
    echo ""
    echo "Please specify accounting directory:"
    echo "  export PBS_ACCT_DIR=/path/to/accounting"
    exit 1
fi

# Parse accounting logs
sje_python pbs_jobs_basic "${ACCT_DIR}" "${START_DATE}" "${END_DATE}" "${OUTPUT_FILE}"

sje_finish_export "PBS" "${OUTPUT_FILE}"
sje_save_state pbs "$(sje_day_end pbs "${END_DATE}")"
sje_next_steps "${OUTPUT_FILE}" "pbs"
