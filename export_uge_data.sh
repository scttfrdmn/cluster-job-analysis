#!/bin/bash
#
# Export UGE/SGE/OGE Job Data with User/Group Information
# Compatible with anonymize_cluster_data.sh
#
# UGE = Univa Grid Engine
# SGE = Sun Grid Engine
# OGE = Open Grid Engine
#
# Usage: ./export_uge_data.sh [options] [START_DATE] [END_DATE]
#   Dates as MM/DD/YYYY (default: one year ago through today)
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
START_DATE=$(sje_date_arg uge start "${1:-}") || exit 1
END_DATE=$(sje_date_arg uge end "${2:-}") || exit 1
sje_check_range uge "${START_DATE}" "${END_DATE}"
OUTPUT_FILE="uge_jobs_with_users_$(date +%Y%m%d).csv"
log_export_start "UGE" "start=${START_DATE} end=${END_DATE} output=${OUTPUT_FILE}"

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

# qacct -b and -e take [[CC]YY]MMDDhhmm[.SS], not MM/DD/YYYY, and select jobs
# by start time. -j prints one record per job; without it qacct prints only a
# usage summary.
QACCT_FROM=$(sje_qacct_from "${START_DATE}") || exit 1
QACCT_BEGIN=$(sje_qacct_time "${QACCT_FROM}" begin)
QACCT_END=$(sje_qacct_time "${END_DATE}" end)
TEMP_FILE=$(mktemp)
QACCT_ERR=$(mktemp)
trap 'rm -f "$TEMP_FILE" "$QACCT_ERR"' EXIT

if ! qacct -b "${QACCT_BEGIN}" -e "${QACCT_END}" -j > "${TEMP_FILE}" 2> "${QACCT_ERR}"; then
    sje_die "qacct query failed (is SGE_ROOT set, and did any job start in the range?)" "$(head -20 "${QACCT_ERR}")"
fi

echo "Parsing accounting data into CSV format..."

UGE_VERSION=$(qconf -help 2>&1 | grep -oE '[0-9]+\.[0-9]+[^ ]*' | head -1 || echo "unknown")

# Parse qacct output into CSV
sje_python uge_jobs_basic "${TEMP_FILE}" "${OUTPUT_FILE}" "uge" "${UGE_VERSION}"
sje_keep_ended uge "${START_DATE}" "${END_DATE}" "${OUTPUT_FILE}"

sje_finish_export "UGE" "${OUTPUT_FILE}"
sje_save_state uge "$(sje_day_end uge "${END_DATE}")"
sje_next_steps "${OUTPUT_FILE}" "uge"
