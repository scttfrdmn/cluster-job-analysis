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

TEMP_FILE=$(mktemp)
SINFO_ERR=$(mktemp)
trap 'rm -f "$TEMP_FILE" "$SINFO_ERR"' EXIT

# sinfo -N lists ALL nodes, whether or not they ran jobs, once per partition.
# Fields are split on "|": %G (GRES) holds commas when a node has several.
if ! sinfo -N --noheader -o "%N|%c|%m|%G|%P|%T|%C" > "${TEMP_FILE}" 2> "${SINFO_ERR}"; then
    sje_die "sinfo failed" "$(head -20 "${SINFO_ERR}")"
fi
sje_python slurm_config "${TEMP_FILE}" "${OUTPUT_FILE}"

echo ""
echo "Cluster configuration exported!"
echo ""

# Calculate summary statistics
sje_python slurm_config_summary "${OUTPUT_FILE}"

echo ""
sje_finish_export "SLURM-config" "${OUTPUT_FILE}"
sje_config_next_steps "${OUTPUT_FILE}" "slurm"
