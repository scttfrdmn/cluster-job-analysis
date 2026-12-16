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
sje_python uge_jobs_basic "${TEMP_FILE}" "${OUTPUT_FILE}" "uge" "${UGE_VERSION}"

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
