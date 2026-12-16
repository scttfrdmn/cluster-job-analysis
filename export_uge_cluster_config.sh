#!/bin/bash
#
# Export UGE/SGE/OGE Cluster Configuration/Inventory
# Shows actual cluster size and composition
# Equivalent to export_slurm_cluster_config.sh
#

set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
# shellcheck source=lib/common.sh
source "${SCRIPT_DIR}/lib/common.sh"

OUTPUT_FILE="uge_cluster_config_$(date +%Y%m%d).csv"

echo "================================================================"
echo "UGE/SGE Cluster Configuration Export"
echo "================================================================"
echo ""
echo "Output file: ${OUTPUT_FILE}"
echo ""

# Check if qhost is available
if ! command -v qhost &> /dev/null; then
    echo "ERROR: qhost command not found. Is UGE/SGE installed?"
    echo ""
    echo "Grid Engine must be installed and SGE_ROOT must be set."
    echo "Try: source /path/to/sge/default/common/settings.sh"
    exit 1
fi

# Detect GE variant
GE_VARIANT="unknown"
if command -v qconf &> /dev/null; then
    VERSION_OUTPUT=$(qconf -help 2>&1 || qconf -sobjl 2>&1 || echo "")
    if echo "${VERSION_OUTPUT}" | grep -qi "univa"; then
        GE_VARIANT="Univa Grid Engine (UGE)"
    elif echo "${VERSION_OUTPUT}" | grep -qi "open grid"; then
        GE_VARIANT="Open Grid Engine (OGE)"
    elif echo "${VERSION_OUTPUT}" | grep -qi "sun grid"; then
        GE_VARIANT="Sun Grid Engine (SGE)"
    else
        GE_VARIANT="Grid Engine"
    fi
fi

echo "Detected variant: ${GE_VARIANT}"
echo ""

TEMP_XML=$(mktemp)
TEMP_TEXT=$(mktemp)
trap 'rm -f "$TEMP_XML" "$TEMP_TEXT"' EXIT

echo "Querying all execution hosts with qhost..."

# Try XML output first (more reliable parsing)
if qhost -F -xml > "${TEMP_XML}" 2>/dev/null; then
    echo "Using XML output format"
    USE_XML=true
else
    echo "XML not available, using text format"
    qhost -F > "${TEMP_TEXT}"
    USE_XML=false
fi

echo ""
echo "Parsing qhost output into CSV format..."

# Parse qhost output into CSV
sje_python uge_config "${USE_XML}" "${TEMP_XML}" "${TEMP_TEXT}" "${OUTPUT_FILE}"

echo ""
echo "================================================================"
echo "UGE/SGE CLUSTER CONFIGURATION SUMMARY"
echo "================================================================"

# Calculate summary statistics
sje_python uge_config_summary "${OUTPUT_FILE}"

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
echo "   ./export_uge_comprehensive.sh 01/01/2024 12/31/2024"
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
