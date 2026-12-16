#!/bin/bash
#
# Comprehensive PBS/Torque/PBS Pro Job Data Export with User/Group Information
# Compatible with anonymize_cluster_data.sh and all analysis tools
#
# Equivalent to export_with_users.sh for SLURM
#
# Supports: PBS Pro, OpenPBS, Torque
#
# Usage: ./export_pbs_comprehensive.sh [options] [START_DATE] [END_DATE]
#   Dates as YYYYMMDD (default: one year ago through today)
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
START_DATE=$(sje_date_arg pbs start "${1:-}") || exit 1
END_DATE=$(sje_date_arg pbs end "${2:-}") || exit 1
sje_check_range pbs "${START_DATE}" "${END_DATE}"
OUTPUT_FILE="pbs_jobs_with_users_$(date +%Y%m%d).csv"

echo "================================================================"
echo "PBS/Torque Comprehensive Job Data Export"
echo "================================================================"
echo ""
echo "Date range: ${START_DATE} to ${END_DATE}"
echo "Output file: ${OUTPUT_FILE}"
echo ""

# Log export start
log_export_start "PBS" "start=${START_DATE} end=${END_DATE} output=${OUTPUT_FILE}"

# Detect PBS variant
PBS_VARIANT="unknown"
if command -v qstat &> /dev/null; then
    # Check version string to determine variant
    VERSION_OUTPUT=$(qstat --version 2>&1 || qstat -B 2>&1 || echo "")
    if grep -qi "pbs pro" <<< "${VERSION_OUTPUT}"; then
        PBS_VARIANT="PBS Pro"
    elif grep -qi "torque" <<< "${VERSION_OUTPUT}"; then
        PBS_VARIANT="Torque"
    elif grep -qi "openpbs" <<< "${VERSION_OUTPUT}"; then
        PBS_VARIANT="OpenPBS"
    else
        PBS_VARIANT="PBS"
    fi
fi

PBS_VERSION=$(qstat --version 2>&1 | grep -oE '[0-9]+\.[0-9]+\.[0-9]+[^ ]*' | head -1 || echo "unknown")
echo "Detected PBS variant: ${PBS_VARIANT} (${PBS_VERSION})"
echo ""

# Find the accounting directory: PBS_ACCT_DIR if set, else the usual places
if [[ -n "${PBS_ACCT_DIR:-}" ]]; then
    if ! validate_file_path "${PBS_ACCT_DIR}"; then
        log_validation_failure "path" "${PBS_ACCT_DIR}"
        exit 1
    fi
    ACCT_DIR_CANDIDATES=("${PBS_ACCT_DIR}")
else
    ACCT_DIR_CANDIDATES=(
        "/var/spool/pbs/server_priv/accounting"
        "/var/spool/torque/server_priv/accounting"
        "/opt/pbs/server_priv/accounting"
        "/usr/spool/pbs/server_priv/accounting"
    )
    if [[ -n "${PBS_HOME:-}" ]]; then
        ACCT_DIR_CANDIDATES=("${PBS_HOME}/server_priv/accounting" "${ACCT_DIR_CANDIDATES[@]}")
    fi
fi
ACCT_DIR=""
for dir in "${ACCT_DIR_CANDIDATES[@]}"; do
    if [[ -d "${dir}" ]]; then
        ACCT_DIR="${dir}"
        break
    fi
done

if [[ -z "${ACCT_DIR}" ]]; then
    echo "ERROR: Cannot find PBS accounting directory"
    echo ""
    echo "Tried:"
    printf '  %s\n' "${ACCT_DIR_CANDIDATES[@]}"
    echo ""
    echo "Please set PBS_HOME or specify accounting directory:"
    echo "  export PBS_HOME=/path/to/pbs"
    echo "  export PBS_ACCT_DIR=/path/to/accounting"
    exit 1
fi

if [[ ! -r "${ACCT_DIR}" ]]; then
    if [[ "${VERBOSE:-0}" == "1" ]]; then
        echo "ERROR: Cannot read accounting directory: ${ACCT_DIR}"
    else
        echo "ERROR: Cannot read accounting directory (set VERBOSE=1 for path)"
    fi
    echo "You may need sudo/root access to read PBS accounting logs"
    log_permission_issue "accounting_directory" "read"
    exit 1
fi

echo "Using accounting directory: ${ACCT_DIR}"
echo ""
echo "Finding accounting files in date range..."

# PBS accounting files are named YYYYMMDD, and old ones may be compressed
# (YYYYMMDD.gz or .bz2). Take one file per day in the range, preferring the
# uncompressed one so a day that is being compressed isn't read twice.
ACCT_DAYS=$(
    for path in "${ACCT_DIR}"/*; do
        name="${path##*/}"
        if [[ "${name}" =~ ^([0-9]{8})(\.gz|\.bz2)?$ ]]; then
            echo "${BASH_REMATCH[1]}"
        fi
    done | sort -u
)
ACCT_FILES=()
for day in ${ACCT_DAYS}; do
    if (( 10#${day} < 10#${START_DATE} || 10#${day} > 10#${END_DATE} )); then
        continue
    fi
    for suffix in "" .gz .bz2; do
        if [[ -e "${ACCT_DIR}/${day}${suffix}" ]]; then
            ACCT_FILES+=("${ACCT_DIR}/${day}${suffix}")
            break
        fi
    done
done

if [[ ${#ACCT_FILES[@]} -eq 0 ]]; then
    echo "ERROR: No accounting files found in date range ${START_DATE} to ${END_DATE}"
    echo ""

    # Show directory listing only in verbose mode (avoid information disclosure)
    if [[ "${VERBOSE:-0}" == "1" ]]; then
        echo "Available files in ${ACCT_DIR}:"
        find "${ACCT_DIR}" -mindepth 1 -maxdepth 1 -exec basename {} \; | sort | head -20
    else
        echo "Set VERBOSE=1 to see available files"
        echo "Example: VERBOSE=1 ./export_pbs_comprehensive.sh"
    fi

    exit 1
fi

echo "Found ${#ACCT_FILES[@]} accounting files"
echo ""

# Check every accounting file before the parser reads it (security check)
echo "Validating accounting files..."
VALIDATION_FAILED=0

for file in "${ACCT_FILES[@]}"; do
    # Check file exists
    if [[ ! -e "${file}" ]]; then
        echo "ERROR: Accounting file does not exist: ${file}" >&2
        log_validation_failure "file_exists" "${file}"
        VALIDATION_FAILED=1
        continue
    fi

    # Check it's a regular file (not directory or special file)
    if [[ ! -f "${file}" ]]; then
        echo "ERROR: Not a regular file: ${file}" >&2
        log_validation_failure "file_type" "${file}"
        VALIDATION_FAILED=1
        continue
    fi

    # Check file is readable
    if [[ ! -r "${file}" ]]; then
        echo "ERROR: Cannot read accounting file: ${file}" >&2
        log_permission_issue "${file}" "read"
        VALIDATION_FAILED=1
        continue
    fi

    # Check file size is reasonable (not empty, not suspiciously large)
    file_size=$(stat -f%z "${file}" 2>/dev/null || stat -c%s "${file}" 2>/dev/null || echo "0")
    if [[ "${file_size}" -eq 0 ]]; then
        echo "WARNING: Accounting file is empty: ${file}" >&2
        log_validation_failure "file_empty" "${file}"
    elif [[ "${file_size}" -gt 10737418240 ]]; then  # > 10GB
        echo "WARNING: Accounting file is very large (>10GB): ${file}" >&2
    fi
done

if [[ "${VALIDATION_FAILED}" -eq 1 ]]; then
    echo "ERROR: Accounting file validation failed" >&2
    echo "Cannot proceed with invalid or inaccessible files" >&2
    exit 1
fi

echo "✓ All accounting files validated"

if [[ "${VERBOSE:-0}" == "1" ]]; then
    echo "================================================================" >&2
    echo "VERBOSE: Accounting files to be parsed:" >&2
    for f in "${ACCT_FILES[@]}"; do echo "  ${f} ($(wc -l < "${f}") lines)" >&2; done
    echo "VERBOSE: First 5 lines of first file:" >&2
    head -5 "${ACCT_FILES[0]}" >&2
    echo "================================================================" >&2
fi

echo "Parsing accounting records..."

# Parse PBS accounting logs
sje_python pbs_jobs "pbs" "${PBS_VARIANT}" "${PBS_VERSION}" "${ACCT_FILES[@]}" "${OUTPUT_FILE}"

sje_finish_export "PBS" "${OUTPUT_FILE}"
sje_save_state pbs "$(sje_day_end pbs "${END_DATE}")"
sje_next_steps "${OUTPUT_FILE}" "pbs"
