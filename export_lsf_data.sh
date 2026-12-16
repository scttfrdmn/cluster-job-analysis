#!/bin/bash
#
# Export IBM Spectrum LSF Job Data with User/Group Information
# Compatible with anonymize_cluster_data.sh
#

set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
# shellcheck source=lib/common.sh
source "${SCRIPT_DIR}/lib/common.sh"

# Configuration
START_DATE="${1:-$(date -d '1 year ago' '+%Y/%m/%d')}"  # YYYY/MM/DD format
END_DATE="${2:-$(date '+%Y/%m/%d')}"
OUTPUT_FILE="lsf_jobs_with_users_$(date +%Y%m%d).csv"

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
echo "     ./anonymize_cluster_data.sh ${OUTPUT_FILE} lsf_jobs_anonymized.csv mapping_secure.txt"
echo ""
echo "  3. Secure the mapping file:"
echo "     chmod 600 mapping_secure.txt"
echo "     sudo mv mapping_secure.txt /root/secure/"
echo ""
