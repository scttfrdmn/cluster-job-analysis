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

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
# shellcheck source=lib/common.sh
source "${SCRIPT_DIR}/lib/common.sh"

# Date range: the arguments, or one year ago through today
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

# Export using qacct
# Format: qacct -j -b start_time -e end_time
# Output is text format, we'll parse it into CSV

TEMP_FILE=$(mktemp)
trap 'rm -f "$TEMP_FILE"' EXIT

qacct -b "${START_DATE}" -e "${END_DATE}" > "${TEMP_FILE}"

echo "Parsing accounting data into CSV format..."

UGE_VERSION=$(qconf -help 2>&1 | grep -oE '[0-9]+\.[0-9]+[^ ]*' | head -1 || echo "unknown")

# Parse qacct output into CSV
sje_python uge_jobs_basic "${TEMP_FILE}" "${OUTPUT_FILE}" "uge" "${UGE_VERSION}"

sje_finish_export "UGE" "${OUTPUT_FILE}"
sje_next_steps "${OUTPUT_FILE}" "uge"
