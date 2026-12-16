#!/bin/bash
#
# Export SLURM Cluster Configuration/Inventory
# Shows actual cluster size and composition
#

set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
# shellcheck source=lib/common.sh
source "${SCRIPT_DIR}/lib/common.sh"

OUTPUT_FILE="slurm_cluster_config_$(date +%Y%m%d).csv"
log_export_start "SLURM-config" "output=${OUTPUT_FILE}"

echo "Exporting SLURM cluster configuration..."
echo "Output file: ${OUTPUT_FILE}"
echo ""

# Check if sinfo is available
if ! command -v sinfo &> /dev/null; then
    echo "ERROR: sinfo command not found. Is SLURM installed?"
    exit 1
fi

echo "Querying cluster configuration..."

# Export with sinfo - shows ALL nodes regardless of whether they ran jobs
sinfo -N -o "%N,%c,%m,%G,%P,%T,%C" --noheader > "${OUTPUT_FILE}.tmp"

# Add header
echo "NodeName,CPUs,Memory,Gres,Partition,State,CPUAllocation" > "${OUTPUT_FILE}"
cat "${OUTPUT_FILE}.tmp" >> "${OUTPUT_FILE}"
rm "${OUTPUT_FILE}.tmp"

echo ""
echo "Cluster configuration exported!"
echo ""

# Calculate summary statistics
sje_python slurm_config_summary "${OUTPUT_FILE}"

echo ""
sje_finish_export "SLURM-config" "${OUTPUT_FILE}"
sje_config_next_steps "${OUTPUT_FILE}" "slurm"
