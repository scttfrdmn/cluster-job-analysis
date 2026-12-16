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

# Options every job exporter takes, anywhere on its command line:
#   --format csv|json|jsonl   output format (default csv)
#   --incremental             start the day after the last export ended, end
#                             yesterday (whole days only); see sje_save_state
#   --state-file FILE         where --incremental keeps its place (default
#                             <script name>_state.json, in the current
#                             directory, so each exporter keeps its own)
#   --reset                   with --incremental: ignore the state and start over
# sje_parse_options "$@" reads them and leaves the other arguments (the dates)
# in SJE_ARGS. Call it as:
#   sje_parse_options "$@" || exit 1
#   set -- ${SJE_ARGS[@]+"${SJE_ARGS[@]}"}
SJE_FORMAT=csv
SJE_INCREMENTAL=0
SJE_RESET=0
SJE_STATE_FILE=""
SJE_ARGS=()
sje_parse_options() {
    SJE_ARGS=()
    while [[ $# -gt 0 ]]; do
        case "$1" in
            --format|--state-file)
                if [[ $# -lt 2 ]]; then
                    echo "ERROR: $1 needs a value" >&2
                    return 1
                fi
                if [[ "$1" == "--format" ]]; then
                    SJE_FORMAT="$2"
                else
                    SJE_STATE_FILE="$2"
                fi
                shift 2
                ;;
            --format=*) SJE_FORMAT="${1#--format=}"; shift ;;
            --state-file=*) SJE_STATE_FILE="${1#--state-file=}"; shift ;;
            --incremental) SJE_INCREMENTAL=1; shift ;;
            --reset) SJE_RESET=1; shift ;;
            --) shift; SJE_ARGS+=("$@"); break ;;
            -?*)
                log_validation_failure "option" "$1"
                echo "ERROR: Unknown option: $1" >&2
                echo "Options: --format csv|json|jsonl, --incremental, --state-file FILE, --reset" >&2
                return 1
                ;;
            *) SJE_ARGS+=("$1"); shift ;;
        esac
    done
    if ! validate_output_format "${SJE_FORMAT}"; then
        log_validation_failure "format" "${SJE_FORMAT}"
        return 1
    fi
    if [[ -n "${SJE_STATE_FILE}" ]] && ! { validate_file_path "${SJE_STATE_FILE}" \
            && validate_output_filename "${SJE_STATE_FILE}"; }; then
        log_validation_failure "state_file" "${SJE_STATE_FILE}"
        return 1
    fi
    if [[ "${SJE_RESET}" == 1 && "${SJE_INCREMENTAL}" != 1 ]]; then
        echo "ERROR: --reset only goes with --incremental" >&2
        return 1
    fi
}

# The state file for --incremental: --state-file, or one named after the
# script, such as export_lsf_data_state.json
sje_state_path() {
    local script
    script=$(basename "$0" .sh)
    echo "${SJE_STATE_FILE:-${script}_state.json}"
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

# Today, yesterday or one year ago: sje_default_date <format> today|yesterday|year_ago
# GNU date takes -d; BSD and macOS date take -v.
sje_default_date() {
    local pattern
    pattern=$(sje_date_pattern "$1") || return 1
    case "$2" in
        year_ago)  date -d '1 year ago' "+${pattern}" 2>/dev/null || date -v-1y "+${pattern}" ;;
        yesterday) date -d 'yesterday' "+${pattern}" 2>/dev/null || date -v-1d "+${pattern}" ;;
        *)         date "+${pattern}" ;;
    esac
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
#
# With --incremental the defaults change: the start is the day after the one
# the state file says the last export covered (one year ago if there is no
# state yet, or with --reset), and the end is yesterday, so only whole days
# are exported and none twice. A date given on the command line still wins.
sje_date_arg() {
    local format="$1" which="$2" value="${3:-}" pattern
    if [[ -z "${value}" && "${SJE_INCREMENTAL}" == 1 ]]; then
        if [[ "${which}" == "end" ]]; then
            value=$(sje_default_date "${format}" yesterday) || return 1
        elif [[ "${SJE_RESET}" != 1 ]]; then
            pattern=$(sje_date_pattern "${format}") || return 1
            value=$(sje_python export_state next "$(sje_state_path)" "${format}" "${pattern}") \
                || return 1
        fi
    fi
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
# With --incremental, a start after the end means the last export already
# covered every whole day: that is not an error, and nothing is written.
sje_check_range() {
    local format="$1" start="$2" end="$3"
    if (( 10#$(sje_date_key "${format}" "${start}") > 10#$(sje_date_key "${format}" "${end}") )); then
        if [[ "${SJE_INCREMENTAL}" == 1 ]]; then
            echo "Up to date: $(sje_state_path) says the last export covered through ${end}."
            echo "Nothing to export until a later day is complete."
            exit 0
        fi
        log_validation_failure "date_range" "${start} > ${end}"
        sje_die "Start date ${start} is after end date ${end}"
    fi
}

# qacct selects jobs by start time. With --incremental, a UGE exporter opens
# qacct's window SJE_LOOKBACK_DAYS (default 31) days before the range, so a job
# that started earlier but ended in the range is found, then keeps only the
# jobs that ended in the range (sje_keep_ended): each job is exported once, by
# the run that covers the day it ended. A job that ran longer than the
# lookback is missed; set SJE_LOOKBACK_DAYS to the longest run time allowed.
# Usage: QACCT_FROM=$(sje_qacct_from <MM/DD/YYYY>) || exit 1
sje_qacct_from() {
    local start="$1" days="${SJE_LOOKBACK_DAYS:-31}"
    if [[ "${SJE_INCREMENTAL}" != 1 ]]; then
        echo "${start}"
        return 0
    fi
    if ! validate_days_back "${days}"; then
        log_validation_failure "lookback_days" "${days}"
        return 1
    fi
    sje_python export_state before "${start}" '%m/%d/%Y' "$((10#${days}))"
}

# With --incremental, keep only the jobs that ended in the range:
# sje_keep_ended <format> <start> <end> <csv>. Does nothing otherwise.
sje_keep_ended() {
    local format="$1" start="$2" end="$3" csv="$4" key counts
    [[ "${SJE_INCREMENTAL}" == 1 ]] || return 0
    key=$(sje_date_key "${format}" "${start}") || return 1
    counts=$(sje_python export_state ended "${csv}" \
        "${key:0:4}-${key:4:2}-${key:6:2}T00:00:00" "$(sje_day_end "${format}" "${end}")") \
        || sje_die "Could not select the jobs that ended in the range"
    echo "Incremental: kept ${counts% *} jobs that ended in the range;" \
        "${counts#* } ended before it (an earlier run has them) or have no end time"
}

# The last second of a day, as the state file records it: sje_day_end <format> <date>
sje_day_end() {
    local key
    key=$(sje_date_key "$1" "$2") || return 1
    echo "${key:0:4}-${key:4:2}-${key:6:2}T23:59:59"
}

# After an --incremental export, record how far it got:
# sje_save_state <scheduler> <covered_until>, where covered_until is
# YYYY-MM-DDTHH:MM:SS local time (see sje_day_end) or @<epoch seconds>.
# Does nothing without --incremental.
sje_save_state() {
    local scheduler="$1" covered="$2" state
    [[ "${SJE_INCREMENTAL}" == 1 ]] || return 0
    state=$(sje_state_path)
    sje_python export_state save "${state}" "${scheduler}" "${covered}" "${SJE_OUTPUT}" "${SJE_RECORDS}" \
        || sje_die "Could not write the state file ${state}"
    echo "Incremental: the next export starts after ${covered#@} (state in ${state})"
    echo ""
}

# Finish a job or config export: sje_finish_export <scheduler> <output_csv>
# Makes sure the output is owner-only, logs the record count, writes a SHA256
# checksum next to it, and prints the closing summary.
# With --format json or jsonl it converts the CSV and removes it. The file it
# leaves is in SJE_OUTPUT and its record count in SJE_RECORDS.
SJE_OUTPUT=""
SJE_RECORDS=0
sje_finish_export() {
    local scheduler="$1" output="$2" lines
    if [[ ! -f "${output}" ]]; then
        log_error "Export failed: scheduler=${scheduler} no output file"
        sje_die "Export produced no output file"
    fi
    chmod 600 "${output}"
    lines=$(wc -l < "${output}")
    SJE_RECORDS=$(( lines > 0 ? lines - 1 : 0 ))
    SJE_OUTPUT="${output}"
    if [[ "${SJE_FORMAT}" != "csv" ]]; then
        SJE_OUTPUT="${output%.csv}.${SJE_FORMAT}"
        SJE_RECORDS=$(sje_python output_format "${output}" "${SJE_OUTPUT}") \
            || sje_die "Could not write ${SJE_OUTPUT}"
        rm -f "${output}"
        chmod 600 "${SJE_OUTPUT}"
    fi
    log_export_complete "${scheduler}" "${SJE_RECORDS}" "${SJE_OUTPUT}"
    generate_checksum "${SJE_OUTPUT}"
    echo "================================================================"
    echo "Export complete: ${SJE_RECORDS} records in ${SJE_OUTPUT}"
    echo "================================================================"
    echo ""
}

# What to do with a job export: sje_next_steps <output_csv> <name_prefix>
# After sje_finish_export it names the file that export left (SJE_OUTPUT).
sje_next_steps() {
    local output="${SJE_OUTPUT:-$1}" prefix="$2" ext
    ext="${output##*.}"
    echo "Next steps:"
    echo "  1. Check the export:"
    echo "     head ${output}"
    echo ""
    echo "  2. Anonymize it:"
    echo "     ./anonymize_cluster_data.sh ${output} ${prefix}_jobs_anonymized.${ext} ${prefix}_mapping.txt"
    echo ""
    echo "  3. Keep ${prefix}_mapping.txt private: it reverses the anonymization."
    echo "     Share only the anonymized file."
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
