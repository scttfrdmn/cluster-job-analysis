#!/bin/bash
#
# Export IBM Spectrum LSF Job Data with User/Group Information
# Compatible with anonymize_cluster_data.sh
#

set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
# shellcheck source=lib/common.sh
source "${SCRIPT_DIR}/lib/common.sh"

# Date range: the arguments, or one year ago through today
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

# Use bhist to export job history
# -l = long format with all details
# -C = specify time range

TEMP_FILE=$(mktemp)
trap 'rm -f "$TEMP_FILE"' EXIT

# Export with bhist
# Note: bhist -l gives detailed output that we'll parse
bhist -C "${START_DATE},${END_DATE}" -l -a > "${TEMP_FILE}"

echo "Parsing LSF output into CSV format..."

# Parse bhist output into CSV
sje_python lsf_jobs_basic "${TEMP_FILE}" "${OUTPUT_FILE}"

sje_finish_export "LSF" "${OUTPUT_FILE}"
sje_next_steps "${OUTPUT_FILE}" "lsf"
