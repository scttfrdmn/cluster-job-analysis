#!/bin/bash
#
# Export PBS/Torque/PBS Pro Job Data with User/Group Information
# Compatible with anonymize_cluster_data.sh
#
# Works with: PBS Pro, OpenPBS, Torque
#

set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
# shellcheck source=lib/common.sh
source "${SCRIPT_DIR}/lib/common.sh"

# Configuration
START_DATE="${1:-$(date -d '1 year ago' +%Y%m%d)}"  # YYYYMMDD format
END_DATE="${2:-$(date +%Y%m%d)}"
OUTPUT_FILE="pbs_jobs_with_users_$(date +%Y%m%d).csv"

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
echo "     ./anonymize_cluster_data.sh ${OUTPUT_FILE} pbs_jobs_anonymized.csv mapping_secure.txt"
echo ""
echo "  3. Secure the mapping file:"
echo "     chmod 600 mapping_secure.txt"
echo "     sudo mv mapping_secure.txt /root/secure/"
echo ""
