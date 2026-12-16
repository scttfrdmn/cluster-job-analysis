#!/bin/bash
#
# Shared shell helpers for the scheduler-job-export scripts.
# Source it from a script: source "${SCRIPT_DIR}/lib/common.sh"
# It also loads validation.sh and security_logging.sh.
#

# This directory, wherever the scripts were installed
SJE_LIB="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"

# shellcheck source=validation.sh
source "${SJE_LIB}/../validation.sh"
# shellcheck source=security_logging.sh
source "${SJE_LIB}/../security_logging.sh"

# Job exports hold real user, group and account names, and config exports hold
# host names. Make every file these scripts create owner-only from the moment
# it exists; a chmod afterwards would leave a window where others can read it.
umask 077

# Run a module from lib/sjexport: sje_python <module> [args...]
# Isolated mode (-I) keeps the working directory, PYTHONPATH and the user site
# directory off sys.path, so a planted csv.py can't replace the standard library.
# -B writes no __pycache__, which under sudo would be owned by root.
sje_python() {
    python3 -I -B "${SJE_LIB}/sje.py" "$@"
}

# Print an error and exit: sje_die <message> [detail]
# The detail (raw scheduler output, paths) is shown only with VERBOSE=1, so a
# normal run doesn't echo internals into logs that get pasted into tickets.
sje_die() {
    echo "ERROR: $1" >&2
    if [[ -n "${2:-}" ]]; then
        if [[ "${VERBOSE:-0}" == "1" ]]; then
            echo "$2" >&2
        else
            echo "Run with VERBOSE=1 for details." >&2
        fi
    fi
    exit 1
}

# The date pattern each scheduler's command line takes
sje_date_pattern() {
    case "$1" in
        slurm) echo '%Y-%m-%d' ;;
        lsf)   echo '%Y/%m/%d' ;;
        pbs)   echo '%Y%m%d' ;;
        uge)   echo '%m/%d/%Y' ;;
        *)     echo "ERROR: Unknown date format: $1" >&2; return 1 ;;
    esac
}

# An example date in a scheduler's format, for error messages
sje_date_example() {
    case "$1" in
        slurm) echo 'YYYY-MM-DD (e.g., 2024-01-31)' ;;
        lsf)   echo 'YYYY/MM/DD (e.g., 2024/01/31)' ;;
        pbs)   echo 'YYYYMMDD (e.g., 20240131)' ;;
        uge)   echo 'MM/DD/YYYY (e.g., 01/31/2024)' ;;
        *)     return 1 ;;
    esac
}

# Today, or one year ago: sje_default_date <format> today|year_ago
# GNU date takes -d; BSD and macOS date take -v.
sje_default_date() {
    local pattern
    pattern=$(sje_date_pattern "$1") || return 1
    if [[ "$2" == "year_ago" ]]; then
        date -d '1 year ago' "+${pattern}" 2>/dev/null || date -v-1y "+${pattern}"
    else
        date "+${pattern}"
    fi
}

# A date as YYYYMMDD, so two dates compare as numbers: sje_date_key <format> <date>
# The date must already have passed validation.
sje_date_key() {
    local d="$2"
    case "$1" in
        slurm|lsf) echo "${d:0:4}${d:5:2}${d:8:2}" ;;
        pbs)       echo "${d}" ;;
        uge)       echo "${d:6:4}${d:0:2}${d:3:2}" ;;
        *)         return 1 ;;
    esac
}

# Validate one date and print it: sje_valid_date <format> <start|end> <date>
# On a bad date it logs the failure, prints the expected format and returns 1.
sje_valid_date() {
    local format="$1" which="$2" value="$3" clean
    if ! clean=$(validate_and_sanitize_date "${value}" "${format}"); then
        log_validation_failure "date" "${value}"
        echo "ERROR: Invalid ${which} date format" >&2
        echo "Expected: $(sje_date_example "${format}")" >&2
        return 1
    fi
    echo "${clean}"
}

# A date argument, or its default, validated: sje_date_arg <format> <start|end> [value]
# The default start is one year ago and the default end is today. On a bad
# date it logs the failure, prints the expected format and returns 1, so call
# it as: START_DATE=$(sje_date_arg slurm start "${1:-}") || exit 1
sje_date_arg() {
    local format="$1" which="$2" value="${3:-}"
    if [[ -z "${value}" ]]; then
        if [[ "${which}" == "start" ]]; then
            value=$(sje_default_date "${format}" year_ago) || return 1
        else
            value=$(sje_default_date "${format}" today) || return 1
        fi
    fi
    sje_valid_date "${format}" "${which}" "${value}"
}

# Exit unless start <= end: sje_check_range <format> <start> <end>
sje_check_range() {
    local format="$1" start="$2" end="$3"
    if (( 10#$(sje_date_key "${format}" "${start}") > 10#$(sje_date_key "${format}" "${end}") )); then
        log_validation_failure "date_range" "${start} > ${end}"
        sje_die "Start date ${start} is after end date ${end}"
    fi
}

# Finish a job or config export: sje_finish_export <scheduler> <output_csv>
# Makes sure the output is owner-only, logs the record count, writes a SHA256
# checksum next to it, and prints the closing summary.
sje_finish_export() {
    local scheduler="$1" output="$2" lines records
    if [[ ! -f "${output}" ]]; then
        log_error "Export failed: scheduler=${scheduler} no output file"
        sje_die "Export produced no output file"
    fi
    chmod 600 "${output}"
    lines=$(wc -l < "${output}")
    records=$(( lines > 0 ? lines - 1 : 0 ))
    log_export_complete "${scheduler}" "${records}" "${output}"
    generate_checksum "${output}"
    echo "================================================================"
    echo "Export complete: ${records} records in ${output}"
    echo "================================================================"
    echo ""
}

# What to do with a job export: sje_next_steps <output_csv> <name_prefix>
sje_next_steps() {
    local output="$1" prefix="$2"
    echo "Next steps:"
    echo "  1. Check the export:"
    echo "     head ${output}"
    echo ""
    echo "  2. Anonymize it:"
    echo "     ./anonymize_cluster_data.sh ${output} ${prefix}_jobs_anonymized.csv ${prefix}_mapping.txt"
    echo ""
    echo "  3. Keep ${prefix}_mapping.txt private: it reverses the anonymization."
    echo "     Share only the anonymized CSV."
    echo ""
}

# What to do with a cluster config export: sje_config_next_steps <output_csv> <name_prefix>
sje_config_next_steps() {
    local output="$1" prefix="$2"
    echo "Next steps:"
    echo "  1. Review the configuration:"
    echo "     head -20 ${output}"
    echo ""
    echo "  2. Standardize the columns, for comparison across schedulers:"
    echo "     python3 standardize_cluster_config.py ${output}"
    echo ""
    echo "  3. Anonymize it with the job export's mapping file, so host IDs match:"
    echo "     ./anonymize_cluster_data.sh ${output} ${prefix}_config_anonymized.csv ${prefix}_mapping.txt"
    echo ""
}

# A UGE date (MM/DD/YYYY) in the form qacct -b and -e take, [[CC]YY]MMDDhhmm[.SS]:
# the first minute of the day for begin, its last second for end.
# Usage: sje_qacct_time <MM/DD/YYYY> begin|end
sje_qacct_time() {
    local day
    day=$(sje_date_key uge "$1") || return 1
    if [[ "$2" == "begin" ]]; then
        echo "${day}0000"
    else
        echo "${day}2359.59"
    fi
}

# LSF job history over a range: sje_lsf_bhist <start> <end> <out> <err> [bhist args...]
# -n 0 reads every event log file; by default bhist reads only the current
# lsb.events, so a long range would silently miss rotated history.
# "No matching job found" is an empty range, not a failure. LSB_DISPLAY_YEAR=Y
# (any lsf.conf setting can be an environment variable) puts the year in times.
sje_lsf_bhist() {
    local start="$1" end="$2" out="$3" err="$4"
    shift 4
    if LSB_DISPLAY_YEAR=Y bhist -C "${start},${end}" -l -n 0 "$@" > "${out}" 2> "${err}"; then
        return 0
    fi
    if grep -qi 'no matching job' "${err}"; then
        : > "${out}"
        return 0
    fi
    return 1
}
