#!/bin/bash
#
# Comprehensive LSF Job Data Export with User/Group Information
# Compatible with anonymize_cluster_data.sh and all analysis tools
#
# Equivalent to export_with_users.sh for SLURM
#
# Usage: ./export_lsf_comprehensive.sh [options] [START_DATE] [END_DATE]
#   Dates as YYYY/MM/DD (default: one year ago through today)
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
START_DATE=$(sje_date_arg lsf start "${1:-}") || exit 1
END_DATE=$(sje_date_arg lsf end "${2:-}") || exit 1
sje_check_range lsf "${START_DATE}" "${END_DATE}"
OUTPUT_FILE="lsf_jobs_with_users_$(date +%Y%m%d).csv"

echo "================================================================"
echo "LSF Comprehensive Job Data Export"
echo "================================================================"
echo ""
echo "Date range: ${START_DATE} to ${END_DATE}"
echo "Output file: ${OUTPUT_FILE}"
echo ""

# Log export start
log_export_start "LSF" "start=${START_DATE} end=${END_DATE} output=${OUTPUT_FILE}"

# Detect LSF version for metadata column
LSF_VERSION=$(lsid 2>/dev/null | awk '/IBM Spectrum LSF|Platform LSF/{print $NF; exit}' || \
              bhosts -V 2>/dev/null | head -1 || echo "unknown")

# Check if bhist is available
if ! command -v bhist &> /dev/null; then
    echo "ERROR: bhist command not found. Is LSF installed?"
    echo ""
    echo "LSF must be installed and LSF_ENVDIR must be set."
    echo "Try: source /path/to/lsf/conf/profile.lsf"
    exit 1
fi

# Check if bacct is available (better for detailed accounting)
HAVE_BACCT=false
if command -v bacct &> /dev/null; then
    HAVE_BACCT=true
    echo "✓ Found bacct (will use for enhanced accounting data)"
fi

echo "Querying LSF accounting database..."
echo "This may take several minutes for large date ranges..."
echo ""

TEMP_FILE=$(mktemp)
BACCT_FILE=$(mktemp)
LSF_ERR=$(mktemp)
trap 'rm -f "$TEMP_FILE" "$BACCT_FILE" "$LSF_ERR"' EXIT

# bhist -l over the range, from every event log file (-n 0, in sje_lsf_bhist).
# -u all exports every user's jobs; by default bhist shows only the caller's.
echo "Running bhist query..."
if ! sje_lsf_bhist "${START_DATE}" "${END_DATE}" "${TEMP_FILE}" "${LSF_ERR}" -u all; then
    echo "WARNING: bhist -u all failed, so this export holds only your own jobs." >&2
    log_security_event "WARN" "LSF export: bhist -u all failed, exporting the caller's jobs only"
    sje_lsf_bhist "${START_DATE}" "${END_DATE}" "${TEMP_FILE}" "${LSF_ERR}" \
        || sje_die "bhist query failed" "$(head -20 "${LSF_ERR}")"
fi

if [[ "${VERBOSE:-0}" == "1" ]]; then
    echo "================================================================" >&2
    echo "VERBOSE: Raw bhist output (first 20 lines):" >&2
    head -20 "${TEMP_FILE}" >&2
    echo "  ... ($(wc -l < "${TEMP_FILE}") total lines)" >&2
    echo "================================================================" >&2
fi

# If bacct is available, also query it: it fills in what bhist left blank and
# adds jobs whose events have rotated out of lsb.events
if [[ "${HAVE_BACCT}" == true ]]; then
    echo "Running bacct query for resource usage..."
    # bacct -C reads lsb.acct and the archived lsb.acct.N files; -u all
    # covers every user, not only the caller.
    if ! LSB_DISPLAY_YEAR=Y bacct -C "${START_DATE},${END_DATE}" -l -u all \
            > "${BACCT_FILE}" 2> "${LSF_ERR}"; then
        echo "Warning: bacct query failed, will use bhist data only"
        HAVE_BACCT=false
    fi
fi

echo ""
echo "Parsing LSF output into standardized CSV format..."

# Parse bhist output into CSV
sje_python lsf_jobs "${TEMP_FILE}" "${BACCT_FILE}" "${OUTPUT_FILE}" "${HAVE_BACCT}" "lsf" "${LSF_VERSION}" \
    "${END_DATE}"

sje_finish_export "LSF" "${OUTPUT_FILE}"
sje_save_state lsf "$(sje_day_end lsf "${END_DATE}")"
sje_next_steps "${OUTPUT_FILE}" "lsf"
