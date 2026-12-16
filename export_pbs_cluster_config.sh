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
log_export_start "PBS-config" "output=${OUTPUT_FILE}"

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
if grep -qi "pbs pro" <<< "${VERSION_OUTPUT}"; then
    PBS_VARIANT="PBS Pro"
elif grep -qi "torque" <<< "${VERSION_OUTPUT}"; then
    PBS_VARIANT="Torque"
elif grep -qi "openpbs" <<< "${VERSION_OUTPUT}"; then
    PBS_VARIANT="OpenPBS"
else
    PBS_VARIANT="PBS"
fi

echo "Detected PBS variant: ${PBS_VARIANT}"
echo ""

TEMP_FILE=$(mktemp)
PBS_ERR=$(mktemp)
trap 'rm -f "$TEMP_FILE" "$PBS_ERR"' EXIT

echo "Querying all nodes with pbsnodes..."

# Get all node information
# -a = all nodes
# -S = show also unavailable nodes
# (errors go to their own file: in the output they would be read as node names)
if ! pbsnodes -a > "${TEMP_FILE}" 2> "${PBS_ERR}"; then
    echo "Warning: pbsnodes -a failed, trying without -a"
    pbsnodes > "${TEMP_FILE}" 2> "${PBS_ERR}" || sje_die "pbsnodes failed" "$(head -20 "${PBS_ERR}")"
fi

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
sje_finish_export "PBS-config" "${OUTPUT_FILE}"
sje_config_next_steps "${OUTPUT_FILE}" "pbs"
