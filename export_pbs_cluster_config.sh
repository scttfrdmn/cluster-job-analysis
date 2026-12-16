#!/bin/bash
#
# Export PBS/Torque/PBS Pro Cluster Configuration/Inventory
# Shows actual cluster size and composition
# Equivalent to export_slurm_cluster_config.sh
#

set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
# shellcheck source=lib/common.sh
source "${SCRIPT_DIR}/lib/common.sh"

OUTPUT_FILE="pbs_cluster_config_$(date +%Y%m%d).csv"

echo "================================================================"
echo "PBS/Torque Cluster Configuration Export"
echo "================================================================"
echo ""
echo "Output file: ${OUTPUT_FILE}"
echo ""

# Check if pbsnodes is available
if ! command -v pbsnodes &> /dev/null; then
    echo "ERROR: pbsnodes command not found. Is PBS/Torque installed?"
    echo ""
    echo "PBS/Torque must be installed and in your PATH"
    exit 1
fi

# Detect PBS variant
PBS_VARIANT="unknown"
VERSION_OUTPUT=$(pbsnodes --version 2>&1 || echo "")
if echo "${VERSION_OUTPUT}" | grep -qi "pbs pro"; then
    PBS_VARIANT="PBS Pro"
elif echo "${VERSION_OUTPUT}" | grep -qi "torque"; then
    PBS_VARIANT="Torque"
elif echo "${VERSION_OUTPUT}" | grep -qi "openpbs"; then
    PBS_VARIANT="OpenPBS"
else
    PBS_VARIANT="PBS"
fi

echo "Detected PBS variant: ${PBS_VARIANT}"
echo ""

TEMP_FILE=$(mktemp)
trap 'rm -f "$TEMP_FILE"' EXIT

echo "Querying all nodes with pbsnodes..."

# Get all node information
# -a = all nodes
# -S = show also unavailable nodes
pbsnodes -a > "${TEMP_FILE}" 2>&1 || {
    echo "Warning: pbsnodes -a failed, trying without -a"
    pbsnodes > "${TEMP_FILE}"
}

echo ""
echo "Parsing pbsnodes output into CSV format..."

# Parse pbsnodes output into CSV
sje_python pbs_config "${TEMP_FILE}" "${OUTPUT_FILE}"

echo ""
echo "================================================================"
echo "PBS CLUSTER CONFIGURATION SUMMARY"
echo "================================================================"

# Calculate summary statistics
sje_python pbs_config_summary "${OUTPUT_FILE}"

echo ""
echo "================================================================"
echo "EXPORT COMPLETE"
echo "================================================================"
echo ""
echo "Configuration file: ${OUTPUT_FILE}"
echo ""
echo "Next steps:"
echo ""
echo "1. Review the configuration:"
echo "   head -20 ${OUTPUT_FILE}"
echo ""
echo "2. Standardize format (for cross-scheduler comparison):"
echo "   python3 standardize_cluster_config.py ${OUTPUT_FILE}"
echo ""
echo "3. Compare with job data to calculate utilization:"
echo "   # Export job data first:"
echo "   ./export_pbs_comprehensive.sh 20240101 20241231"
echo "   "
echo "   # Then analyze utilization:"
echo "   python3 analyze_concurrent_load.py"
echo ""
echo "4. Calculate true utilization:"
echo "   # From this config: Total capacity"
echo "   # From job data: Peak and mean usage"
echo "   # Utilization = usage / capacity"
echo ""
echo "================================================================"
echo ""
