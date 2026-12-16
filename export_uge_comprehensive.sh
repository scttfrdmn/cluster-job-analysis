#!/bin/bash
#
# Comprehensive UGE/SGE/OGE Job Data Export with User/Group Information
# Compatible with anonymize_cluster_data.sh and all analysis tools
#
# Equivalent to export_with_users.sh for SLURM
#
# Supports: Univa Grid Engine (UGE), Sun Grid Engine (SGE), Open Grid Engine (OGE)
#
# NOTE: Parallel Environment (PE) job handling:
#  - PE name captured in 'pe_name' field (e.g., "mpi", "smp", "openmpi")
#  - Node count estimated for large PE jobs (slots >= 48 cores)
#  - qacct limitation: only shows one hostname for multi-node PE jobs
#
# Usage: ./export_uge_comprehensive.sh [options] [START_DATE] [END_DATE]
#   Dates as MM/DD/YYYY (default: one year ago through today)
#   --format csv|json|jsonl, --incremental, --state-file FILE, --reset:
#   see "Output formats and incremental exports" in README.md

set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
# shellcheck source=lib/common.sh
source "${SCRIPT_DIR}/lib/common.sh"

# Date range: the arguments, or one year ago through today
# --format, --incremental, --state-file and --reset, anywhere; the rest are dates
sje_parse_options "$@" || exit 1
set -- ${SJE_ARGS[@]+"${SJE_ARGS[@]}"}
START_DATE=$(sje_date_arg uge start "${1:-}") || exit 1
END_DATE=$(sje_date_arg uge end "${2:-}") || exit 1
sje_check_range uge "${START_DATE}" "${END_DATE}"
OUTPUT_FILE="uge_jobs_with_users_$(date +%Y%m%d).csv"

echo "================================================================"
echo "UGE/SGE Comprehensive Job Data Export"
echo "================================================================"
echo ""
echo "Date range: ${START_DATE} to ${END_DATE}"
echo "Output file: ${OUTPUT_FILE}"
echo ""

# Log export start
log_export_start "UGE" "start=${START_DATE} end=${END_DATE} output=${OUTPUT_FILE}"

# Check if qacct is available
if ! command -v qacct &> /dev/null; then
    echo "ERROR: qacct command not found. Is UGE/SGE installed?"
    echo ""
    echo "Grid Engine must be installed and SGE_ROOT must be set."
    echo "Try: source /path/to/sge/default/common/settings.sh"
    exit 1
fi

# Detect GE variant
GE_VARIANT="unknown"
if command -v qconf &> /dev/null; then
    VERSION_OUTPUT=$(qconf -help 2>&1 || qconf -sobjl 2>&1 || echo "")
    if grep -qi "univa" <<< "${VERSION_OUTPUT}"; then
        GE_VARIANT="Univa Grid Engine (UGE)"
    elif grep -qi "open grid" <<< "${VERSION_OUTPUT}"; then
        GE_VARIANT="Open Grid Engine (OGE)"
    elif grep -qi "sun grid" <<< "${VERSION_OUTPUT}"; then
        GE_VARIANT="Sun Grid Engine (SGE)"
    else
        GE_VARIANT="Grid Engine"
    fi
fi

GE_VERSION=$(qconf -help 2>&1 | grep -oE '[0-9]+\.[0-9]+[^ ]*' | head -1 || echo "unknown")
echo "Detected variant: ${GE_VARIANT} (${GE_VERSION})"
echo ""

# Check accounting file access
if [[ -n "${SGE_ROOT:-}" ]]; then
    ACCT_FILE="${SGE_ROOT}/${SGE_CELL:-default}/common/accounting"
    if [[ -f "${ACCT_FILE}" ]]; then
        echo "Found accounting file: ${ACCT_FILE}"
    fi
fi

TEMP_FILE=$(mktemp)
PE_CONFIG_FILE=$(mktemp)
trap 'rm -f "$TEMP_FILE" "$PE_CONFIG_FILE"' EXIT

# Query PE configurations for better node count estimation
if command -v qconf &> /dev/null; then
    echo "Querying parallel environment configurations..."
    # Get list of all PEs
    PE_LIST=$(qconf -spl 2>/dev/null || echo "")

    if [[ -n "${PE_LIST}" ]]; then
        # For each PE, get its allocation rule
        echo "pe_name,allocation_rule,slots_per_host" > "${PE_CONFIG_FILE}"

        for pe in ${PE_LIST}; do
            PE_DETAILS=$(qconf -sp "${pe}" 2>/dev/null || echo "")
            if [[ -n "${PE_DETAILS}" ]]; then
                # Extract allocation_rule
                # (awk, not grep | awk: under pipefail a PE without the line would stop the export)
                ALLOC_RULE=$(awk '$1 == "allocation_rule" {print $2}' <<< "${PE_DETAILS}")

                # Determine slots per host from allocation rule
                if [[ "${ALLOC_RULE}" =~ ^[0-9]+$ ]]; then
                    # Fixed number = slots per host
                    SLOTS_PER_HOST="${ALLOC_RULE}"
                elif [[ "${ALLOC_RULE}" == "\$pe_slots" ]]; then
                    # All on one host (SMP)
                    SLOTS_PER_HOST="SMP"
                elif [[ "${ALLOC_RULE}" == "\$fill_up" ]]; then
                    SLOTS_PER_HOST="fill_up"
                elif [[ "${ALLOC_RULE}" == "\$round_robin" ]]; then
                    SLOTS_PER_HOST="round_robin"
                else
                    SLOTS_PER_HOST="unknown"
                fi

                echo "${pe},${ALLOC_RULE},${SLOTS_PER_HOST}" >> "${PE_CONFIG_FILE}"
            fi
        done

        NUM_PES=$(tail -n +2 "${PE_CONFIG_FILE}" | wc -l | tr -d ' ')
        echo "Found ${NUM_PES} parallel environments"
    else
        echo "No parallel environments configured or access denied"
    fi
    echo ""
fi

echo "Querying accounting database with qacct..."
echo "This may take several minutes for large date ranges..."
echo ""

# qacct -b and -e take [[CC]YY]MMDDhhmm[.SS], not MM/DD/YYYY, and select jobs
# by start time. -j prints one record per job; without it qacct prints only a
# usage summary. -j goes last: its job name argument is optional.
QACCT_FROM=$(sje_qacct_from "${START_DATE}") || exit 1
QACCT_BEGIN=$(sje_qacct_time "${QACCT_FROM}" begin)
QACCT_END=$(sje_qacct_time "${END_DATE}" end)
QACCT_ERR=$(mktemp)
trap 'rm -f "$TEMP_FILE" "$PE_CONFIG_FILE" "$QACCT_ERR"' EXIT

if ! qacct -b "${QACCT_BEGIN}" -e "${QACCT_END}" -j > "${TEMP_FILE}" 2> "${QACCT_ERR}"; then
    sje_die "qacct query failed. Common causes:
  - SGE_ROOT or SGE_CELL not set (source your cell's settings.sh)
  - The accounting file isn't readable by this user
  - No job started in the range" "$(head -20 "${QACCT_ERR}")"
fi

echo ""

if [[ "${VERBOSE:-0}" == "1" ]]; then
    echo "================================================================" >&2
    echo "VERBOSE: Raw qacct output (first 30 lines):" >&2
    head -30 "${TEMP_FILE}" >&2
    echo "  ... ($(wc -l < "${TEMP_FILE}") total lines)" >&2
    echo "================================================================" >&2
fi

echo "Parsing qacct output into standardized CSV format..."

# Parse qacct output into CSV
sje_python uge_jobs "${TEMP_FILE}" "${PE_CONFIG_FILE}" "${OUTPUT_FILE}" "uge" "${GE_VARIANT}" "${GE_VERSION}"
sje_keep_ended uge "${START_DATE}" "${END_DATE}" "${OUTPUT_FILE}"

sje_finish_export "UGE" "${OUTPUT_FILE}"
sje_save_state uge "$(sje_day_end uge "${END_DATE}")"
sje_next_steps "${OUTPUT_FILE}" "uge"
