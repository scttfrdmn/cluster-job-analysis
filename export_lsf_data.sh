#!/bin/bash
#
# Export IBM Spectrum LSF Job Data with User/Group Information
# Compatible with anonymize_cluster_data.sh
#
# Usage: ./export_lsf_data.sh [options] [START_DATE] [END_DATE]
#   Dates as YYYY/MM/DD (default: one year ago through today)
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
START_DATE=$(sje_date_arg lsf start "${1:-}") || exit 1
END_DATE=$(sje_date_arg lsf end "${2:-}") || exit 1
sje_check_range lsf "${START_DATE}" "${END_DATE}"
OUTPUT_FILE="lsf_jobs_with_users_$(date +%Y%m%d).csv"
log_export_start "LSF" "start=${START_DATE} end=${END_DATE} output=${OUTPUT_FILE}"

echo "Exporting LSF job data with user/group information..."
echo "Date range: ${START_DATE} to ${END_DATE}"
echo "Output file: ${OUTPUT_FILE}"
echo ""

# Check if bhist is available
if ! command -v bhist &> /dev/null; then
    echo "ERROR: bhist command not found. Is LSF installed?"
    exit 1
fi

echo "Querying LSF accounting database (this may take several minutes)..."

TEMP_FILE=$(mktemp)
LSF_ERR=$(mktemp)
trap 'rm -f "$TEMP_FILE" "$LSF_ERR"' EXIT

# bhist -l over the range, from every event log file (-n 0, in sje_lsf_bhist).
# -u all exports every user's jobs; by default bhist shows only the caller's.
if ! sje_lsf_bhist "${START_DATE}" "${END_DATE}" "${TEMP_FILE}" "${LSF_ERR}" -u all; then
    echo "WARNING: bhist -u all failed, so this export holds only your own jobs." >&2
    log_security_event "WARN" "LSF export: bhist -u all failed, exporting the caller's jobs only"
    sje_lsf_bhist "${START_DATE}" "${END_DATE}" "${TEMP_FILE}" "${LSF_ERR}" \
        || sje_die "bhist query failed" "$(head -20 "${LSF_ERR}")"
fi

echo "Parsing LSF output into CSV format..."

# Parse bhist output into CSV
sje_python lsf_jobs_basic "${TEMP_FILE}" "${OUTPUT_FILE}" "${END_DATE}"

sje_finish_export "LSF" "${OUTPUT_FILE}"
sje_save_state lsf "$(sje_day_end lsf "${END_DATE}")"
sje_next_steps "${OUTPUT_FILE}" "lsf"
