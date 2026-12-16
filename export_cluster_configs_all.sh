#!/bin/bash
#
# Export Cluster Configuration for All Schedulers
# Auto-detects which scheduler is installed and exports config
#

set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
# shellcheck source=lib/common.sh
source "${SCRIPT_DIR}/lib/common.sh"

OUTPUT_DIR="cluster_configs_$(date +%Y%m%d)"
mkdir -p "${OUTPUT_DIR}"

echo "================================"
echo "CLUSTER CONFIGURATION EXPORT"
echo "================================"
echo ""
echo "Detecting installed schedulers..."
echo ""

FOUND_SCHEDULER=false

# ==============================================================================
# SLURM
# ==============================================================================
if command -v sinfo &> /dev/null; then
    echo "✓ Found SLURM"
    FOUND_SCHEDULER=true

    sinfo -N -o "%N,%c,%m,%G,%P,%T,%C" --noheader > "${OUTPUT_DIR}/slurm_nodes.tmp"
    echo "NodeName,CPUs,Memory,Gres,Partition,State,CPUAllocation" > "${OUTPUT_DIR}/slurm_config.csv"
    cat "${OUTPUT_DIR}/slurm_nodes.tmp" >> "${OUTPUT_DIR}/slurm_config.csv"
    rm "${OUTPUT_DIR}/slurm_nodes.tmp"

    echo "  Exported: ${OUTPUT_DIR}/slurm_config.csv"
fi

# ==============================================================================
# UGE/SGE
# ==============================================================================
if command -v qhost &> /dev/null; then
    echo "✓ Found UGE/SGE"
    FOUND_SCHEDULER=true

    # qhost shows all execution hosts
    qhost -F -xml > "${OUTPUT_DIR}/uge_hosts.xml"

    # Parse XML to CSV
    sje_python bundle_uge_config "${OUTPUT_DIR}/uge_hosts.xml" "${OUTPUT_DIR}/uge_config.csv"
    echo "  Exported: ${OUTPUT_DIR}/uge_config.csv"
fi

# ==============================================================================
# PBS/Torque
# ==============================================================================
if command -v pbsnodes &> /dev/null; then
    echo "✓ Found PBS/Torque"
    FOUND_SCHEDULER=true

    # pbsnodes -a shows all nodes
    pbsnodes -a > "${OUTPUT_DIR}/pbs_nodes.txt"

    # Parse pbsnodes output to CSV
    sje_python bundle_pbs_config "${OUTPUT_DIR}/pbs_nodes.txt" "${OUTPUT_DIR}/pbs_config.csv"
    echo "  Exported: ${OUTPUT_DIR}/pbs_config.csv"
fi

# ==============================================================================
# LSF
# ==============================================================================
if command -v bhosts &> /dev/null; then
    echo "✓ Found LSF"
    FOUND_SCHEDULER=true

    # bhosts -l gives detailed info
    bhosts -w > "${OUTPUT_DIR}/lsf_hosts.txt"

    # Also get lshosts for hardware info
    if command -v lshosts &> /dev/null; then
        lshosts -w > "${OUTPUT_DIR}/lsf_lshosts.txt"
    fi

    # Parse bhosts output
    sje_python bundle_lsf_config "${OUTPUT_DIR}/lsf_hosts.txt" "${OUTPUT_DIR}/lsf_config.csv" "${OUTPUT_DIR}/lsf_lshosts.txt"
    echo "  Exported: ${OUTPUT_DIR}/lsf_config.csv"
fi

# ==============================================================================
# HTCondor
# ==============================================================================
if command -v condor_status &> /dev/null; then
    echo "✓ Found HTCondor"
    FOUND_SCHEDULER=true

    # condor_status shows all slots
    condor_status -af:ht Machine Cpus Memory TotalSlots State Activity > "${OUTPUT_DIR}/condor_status.tmp"

    echo "Machine,Cpus,Memory,TotalSlots,State,Activity" > "${OUTPUT_DIR}/htcondor_config.csv"
    cat "${OUTPUT_DIR}/condor_status.tmp" >> "${OUTPUT_DIR}/htcondor_config.csv"
    rm "${OUTPUT_DIR}/condor_status.tmp"

    echo "  Exported: ${OUTPUT_DIR}/htcondor_config.csv"
fi

# ==============================================================================
# SUMMARY
# ==============================================================================
echo ""
if [[ "${FOUND_SCHEDULER}" = false ]]; then
    echo "ERROR: No supported scheduler found!"
    echo ""
    echo "Supported schedulers:"
    echo "  - SLURM (sinfo)"
    echo "  - UGE/SGE (qhost)"
    echo "  - PBS/Torque (pbsnodes)"
    echo "  - LSF (bhosts)"
    echo "  - HTCondor (condor_status)"
    exit 1
fi

echo "================================"
echo "CONFIGURATION EXPORT COMPLETE"
echo "================================"
echo ""
echo "Configuration files saved in: ${OUTPUT_DIR}/"
echo ""
echo "Next steps:"
echo "  1. Review the configuration files:"
echo "     ls -lh ${OUTPUT_DIR}/"
echo ""
echo "  2. Standardize the columns, for comparison across schedulers:"
echo "     python3 standardize_cluster_config.py ${OUTPUT_DIR}/<file>.csv"
echo ""
echo "  3. Anonymize each file with the job export's mapping file, so host IDs match."
echo ""
