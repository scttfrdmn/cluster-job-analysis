#!/bin/bash
#
# Service Unit (SU) report from a job export
#
# Adds per-job SU columns (core_hours, cpu_hours, gpu_hours, mem_gb_hours,
# su_weight, su) to any job export, CSV, JSON or JSON Lines, and writes one
# summary CSV per grouping column: jobs and totals per user, account, ...
# The model and weights come from an INI config (see su.example.ini); without
# one, an SU is a core-hour (CPUs x walltime hours).
#
# Usage: ./su_report.sh [--config FILE] [--by COLUMNS] [--period day|week|month]
#                       <jobs_file> [output_prefix]
#

set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
# shellcheck source=lib/common.sh
source "${SCRIPT_DIR}/lib/common.sh"

usage() {
    cat << USAGE
Usage: $0 [options] <jobs_file> [output_prefix]

Adds service units (SUs) to a job export and summarizes them.

Arguments:
  jobs_file       A job export (CSV, or JSON / JSON Lines from --format),
                  anonymized or not
  output_prefix   Start of the output names (default: jobs_file without
                  its extension)

Options:
  --config FILE   INI file with the SU model and weights (see su.example.ini).
                  Default: SU = core-hours, weight 1
  --by COLUMNS    Comma-separated columns to summarize by, from: user, group,
                  account, partition, queue, qos, node_type
                  (default: user, account, and partition or queue)
  --period P      Also split each summary by the day, week or month jobs
                  ended in
  --help, -h      Show this help

Writes:
  <prefix>_su.<ext>          the jobs, with the SU columns added
  <prefix>_su_by_<col>.csv   one summary per --by column
USAGE
    exit "${1:-1}"
}

CONFIG="-"
BY="auto"
PERIOD="-"
POSITIONAL=()
while [[ $# -gt 0 ]]; do
    case "$1" in
        --config|--by|--period)
            [[ $# -ge 2 ]] || { echo "ERROR: $1 needs a value" >&2; usage 1; }
            case "$1" in
                --config) CONFIG="$2" ;;
                --by) BY="$2" ;;
                *) PERIOD="$2" ;;
            esac
            shift 2
            ;;
        --help|-h) usage 0 ;;
        --) shift; POSITIONAL+=("$@"); break ;;
        -?*)
            log_validation_failure "option" "$1"
            echo "ERROR: Unknown option: $1" >&2
            usage 1
            ;;
        *) POSITIONAL+=("$1"); shift ;;
    esac
done

if [[ ${#POSITIONAL[@]} -lt 1 || ${#POSITIONAL[@]} -gt 2 ]]; then
    echo "ERROR: Expected a jobs file and optionally an output prefix" >&2
    usage 1
fi
INPUT="${POSITIONAL[0]}"

# The paths go to Python as arguments, never into code; still, refuse
# traversal and odd characters as the other scripts do.
check_path() {
    local kind="$1" path="$2"
    if ! validate_file_path "${path}" || ! validate_output_filename "${path}"; then
        log_validation_failure "${kind}" "${path}"
        exit 1
    fi
}

check_path "input" "${INPUT}"
if ! validate_readable_file "${INPUT}"; then
    log_file_access "read" "${INPUT}" "failed"
    exit 1
fi
case "${INPUT}" in
    *.jsonl) EXT=jsonl ;;
    *.json) EXT=json ;;
    *) EXT=csv ;;
esac
PREFIX="${POSITIONAL[1]:-${INPUT%.*}}"
check_path "output_prefix" "${PREFIX}"
if [[ "${CONFIG}" != "-" ]]; then
    check_path "config" "${CONFIG}"
    if ! validate_readable_file "${CONFIG}"; then
        log_file_access "read" "${CONFIG}" "failed"
        exit 1
    fi
fi
if [[ ! "${BY}" =~ ^[a-z_]+(,[a-z_]+)*$ ]]; then
    log_validation_failure "su_by" "${BY}"
    echo "ERROR: --by takes column names separated by commas, such as user,account" >&2
    exit 1
fi
if [[ "${PERIOD}" != "-" && ! "${PERIOD}" =~ ^(day|week|month)$ ]]; then
    log_validation_failure "su_period" "${PERIOD}"
    echo "ERROR: --period takes day, week or month" >&2
    exit 1
fi

JOBS_OUT="${PREFIX}_su.${EXT}"
if [[ "${JOBS_OUT}" == "${INPUT}" ]]; then
    sje_die "The output ${JOBS_OUT} would replace the input; choose another prefix"
fi

log_export_start "su_report" "input=${INPUT} config=${CONFIG} by=${BY} period=${PERIOD}"
echo "Computing service units for ${INPUT}..."
if ! REPORT=$(sje_python su "${INPUT}" "${JOBS_OUT}" "${PREFIX}" "${CONFIG}" "${BY}" "${PERIOD}"); then
    log_error "SU report failed: input='$(basename "${INPUT}")'"
    sje_die "SU report failed"
fi
printf '%s\n' "${REPORT}"

# Every file the report wrote: owner-only, with a checksum
JOBS=$(sed -n 's/^Jobs: //p' <<< "${REPORT}")
WRITTEN=$(sed -n -e 's/^Jobs with SU columns: //p' -e 's/^Summary by [a-z_]*: //p' <<< "${REPORT}")
FIRST_SUMMARY=$(sed -n 's/^Summary by [a-z_]*: //p' <<< "${REPORT}")
FIRST_SUMMARY="${FIRST_SUMMARY%%$'\n'*}"
while IFS= read -r written; do
    chmod 600 "${written}"
    generate_checksum "${written}" > /dev/null
done <<< "${WRITTEN}"
echo "Each file is owner-only (600), with a SHA256 checksum next to it (.sha256)."
log_export_complete "su_report" "${JOBS:-0}" "${JOBS_OUT}"

echo ""
echo "Next steps:"
echo "  1. Check the totals:"
echo "     column -s, -t < ${FIRST_SUMMARY}"
echo ""
echo "  2. Before sharing, anonymize each summary with the job export's mapping"
echo "     file, so its IDs match the anonymized jobs (or run this report on the"
echo "     anonymized export instead)."
echo ""
