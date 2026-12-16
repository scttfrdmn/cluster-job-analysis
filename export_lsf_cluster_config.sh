#!/bin/bash
#
# Export LSF Cluster Configuration/Inventory
# Shows actual cluster size and composition
# Equivalent to export_slurm_cluster_config.sh
#

set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
# shellcheck source=lib/common.sh
source "${SCRIPT_DIR}/lib/common.sh"

OUTPUT_FILE="lsf_cluster_config_$(date +%Y%m%d).csv"
log_export_start "LSF-config" "output=${OUTPUT_FILE}"

echo "================================================================"
echo "LSF Cluster Configuration Export"
echo "================================================================"
echo ""
echo "Output file: ${OUTPUT_FILE}"
echo ""

# Check if LSF commands are available
if ! command -v bhosts &> /dev/null; then
    echo "ERROR: bhosts command not found. Is LSF installed?"
    echo ""
    echo "LSF must be installed and LSF_ENVDIR must be set."
    echo "Try: source /path/to/lsf/conf/profile.lsf"
    exit 1
fi

if ! command -v lshosts &> /dev/null; then
    echo "WARNING: lshosts command not found."
    echo "Will use bhosts only (less detailed hardware info)"
fi

TEMP_BHOSTS=$(mktemp)
TEMP_LSHOSTS=$(mktemp)
trap 'rm -f "$TEMP_BHOSTS" "$TEMP_LSHOSTS"' EXIT

echo "Querying LSF host information..."
echo ""

# Get bhosts output (host status and load)
echo "Running: bhosts -w"
bhosts -w > "${TEMP_BHOSTS}"

# Get lshosts output (hardware details) if available
if command -v lshosts &> /dev/null; then
    echo "Running: lshosts -w"
    lshosts -w > "${TEMP_LSHOSTS}"
fi

# Get detailed host info with bhosts -l for resource info
TEMP_BHOSTS_DETAIL=$(mktemp)
trap 'rm -f "$TEMP_BHOSTS" "$TEMP_LSHOSTS" "$TEMP_BHOSTS_DETAIL"' EXIT

echo "Running: bhosts -l (detailed host info)"
bhosts -l > "${TEMP_BHOSTS_DETAIL}"

echo ""
echo "Parsing LSF host data into CSV format..."

# Parse LSF output into CSV
sje_python lsf_config "${TEMP_BHOSTS}" "${TEMP_LSHOSTS}" "${TEMP_BHOSTS_DETAIL}" "${OUTPUT_FILE}"

echo ""
echo "================================================================"
echo "LSF CLUSTER CONFIGURATION SUMMARY"
echo "================================================================"

# Calculate summary statistics
sje_python lsf_config_summary "${OUTPUT_FILE}"

echo ""
sje_finish_export "LSF-config" "${OUTPUT_FILE}"
sje_config_next_steps "${OUTPUT_FILE}" "lsf"
