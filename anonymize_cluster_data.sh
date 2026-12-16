#!/bin/bash
#
# Cluster Job Data Anonymization Script
#
# Replaces identifying values in exported job and cluster files (CSV, JSON
# or JSON Lines) with stable anonymous IDs, so the data can be shared for
# analysis.
#
# - Users, groups, accounts, partitions, queues, QoS, reservations, parallel
#   environments and hosts are replaced with IDs such as user_0001.
# - Free-text job names are blanked by default (see --job-names).
# - IDs are stored in a JSON mapping file. Passing the same mapping file on
#   later runs reuses its IDs, so the same name gets the same ID across files
#   and export periods.
# - Host lists such as node[001-004,007] are expanded and each host is mapped,
#   so a host gets the same ID whether it appears alone or in a list.
# - With --project-pattern, a project column links accounts whose names hold
#   the same project number (proj123_general, proj123_cds).
#
# Usage: ./anonymize_cluster_data.sh [options] input.csv output.csv [mapping_file]
#

set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
# lib/common.sh also loads validation.sh and security_logging.sh
# shellcheck source=lib/common.sh
source "${SCRIPT_DIR}/lib/common.sh"

# Color output
RED='\033[0;31m'
GREEN='\033[0;32m'
YELLOW='\033[1;33m'
NC='\033[0m' # No Color

say_info() {
    echo -e "${GREEN}[INFO]${NC} $1"
}

say_warn() {
    echo -e "${YELLOW}[WARN]${NC} $1"
}

say_error() {
    echo -e "${RED}[ERROR]${NC} $1" >&2
}

usage() {
    local exit_code="${1:-1}"
    cat << EOF
Usage: $0 [options] <input_file> <output_file> [mapping_file]

Anonymizes identifying values in cluster job and configuration files.

Arguments:
  input_file     A file from one of the export scripts: CSV, or JSON or
                 JSON Lines (from --format json|jsonl), by its extension
  output_file    Where to write the anonymized data. Its extension (.csv,
                 .json, .jsonl) sets the format, so it can differ from the
                 input's
  mapping_file   JSON file holding the real-name to ID mappings
                 (default: mapping_secure.txt). If the file exists, its IDs
                 are reused and new names are added to it.

Options:
  --job-names MODE   How to handle job names (default: drop)
                       drop  blank the column
                       hash  replace with a keyed per-user hash (job_<hex>),
                             so repeated runs of one job can still be linked
                       keep  pass job names through unchanged (not anonymized)
  --project-pattern REGEX
                     Add a 'project' column at the end, linking accounts that
                     belong to one project. REGEX is searched for in each real
                     account name and needs exactly one capture group, which
                     holds the project number. For accounts proj123_general
                     and proj123_cds, 'proj([0-9]+)' gives both the same
                     project_0001 ID. Accounts that don't match get a blank
                     project. Project IDs are kept in the mapping file. With
                     this option, all new IDs (users, accounts, groups, ...)
                     are numbered in random order rather than sorted order,
                     so they don't reveal the order of the real project
                     numbers. Use the same pattern on every run that shares
                     a mapping file.
  --yes, -y          Continue without asking if the data check finds problems
  --help, -h         Show this help

Columns anonymized (matched by header name, case-insensitive):
  user, uid, username            -> user_0001, ...
  group, gid, groupname          -> group_0001, ...
  account                        -> account_0001, ...
  partition / queue / qos        -> partition_0001 / queue_0001 / qos_0001
  reservation, pe_name           -> reservation_0001, pe_0001
  hostname, nodename, nodelist,
  host, node, exec_host          -> node_0001, ... (host lists are expanded)
  job_name, jobname              -> blank (see --job-names)
  (added with --project-pattern) -> project column: project_0001, ...

Columns known not to identify anyone (times, counts, states) pass through.
Any other column also passes through unchanged and is reported as
unreviewed; check it before sharing the output.

Example:
  $0 jobs_jan.csv jobs_jan_anon.csv mappings.txt
  $0 jobs_feb.csv jobs_feb_anon.csv mappings.txt   # same IDs as January
  $0 --project-pattern 'proj([0-9]+)' jobs_jan.csv jobs_jan_anon.csv mappings.txt

Security Notes:
  - The mapping file allows de-anonymization. Keep it SECURE and RESTRICTED.
  - It is written with permissions 600. Do not share it with the data.
EOF
    exit "${exit_code}"
}

# All file handling is in lib/sjexport/anonymize.py.
#   anonymizer_py check <input_csv>
#   anonymizer_py run <input_csv> <output_csv> <mapping_file> <job_names_mode>
anonymizer_py() {
    sje_python anonymize "$@"
}

# ---------------------------------------------------------------------------
# Arguments
# ---------------------------------------------------------------------------

JOB_NAMES_MODE="drop"
ASSUME_YES=0
POSITIONAL=()
# The Python reads --project-pattern from this variable. Clear any value
# inherited from the environment, so only the option can set it.
unset ANON_PROJECT_PATTERN

while [[ $# -gt 0 ]]; do
    case "$1" in
        --job-names)
            if [[ $# -lt 2 ]]; then
                say_error "--job-names needs a value: drop, hash or keep"
                usage 1
            fi
            JOB_NAMES_MODE="$2"
            shift 2
            ;;
        --job-names=*)
            JOB_NAMES_MODE="${1#*=}"
            shift
            ;;
        --project-pattern)
            if [[ $# -lt 2 ]]; then
                say_error "--project-pattern needs a regular expression, such as 'proj([0-9]+)'"
                usage 1
            fi
            # Exported, not passed as an argument: see PROJECT_PATTERN_ENV.
            # Never echoed or logged, since it can describe a site's naming.
            export ANON_PROJECT_PATTERN="$2"
            shift 2
            ;;
        --project-pattern=*)
            export ANON_PROJECT_PATTERN="${1#*=}"
            shift
            ;;
        --yes|-y)
            ASSUME_YES=1
            shift
            ;;
        --help|-h)
            usage 0
            ;;
        --)
            shift
            POSITIONAL+=("$@")
            break
            ;;
        -*)
            say_error "Unknown option: $1"
            usage 1
            ;;
        *)
            POSITIONAL+=("$1")
            shift
            ;;
    esac
done

if [[ ${#POSITIONAL[@]} -lt 2 ]] || [[ ${#POSITIONAL[@]} -gt 3 ]]; then
    say_error "Expected an input file, an output file and optionally a mapping file"
    usage 1
fi

case "${JOB_NAMES_MODE}" in
    drop|hash|keep) ;;
    *)
        say_error "Unknown --job-names mode '${JOB_NAMES_MODE}' (expected drop, hash or keep)"
        exit 1
        ;;
esac

INPUT_CSV="${POSITIONAL[0]}"
OUTPUT_CSV="${POSITIONAL[1]}"
MAPPING_FILE="${POSITIONAL[2]:-mapping_secure.txt}"

for path in "${INPUT_CSV}" "${OUTPUT_CSV}" "${MAPPING_FILE}"; do
    if ! validate_file_path "${path}" 2>/dev/null; then
        log_validation_failure "file_path" "${path}"
        say_error "Path contains directory traversal: ${path}"
        exit 1
    fi
done

if ! validate_readable_file "${INPUT_CSV}" 2>/dev/null; then
    log_file_access "read" "${INPUT_CSV}" "failed"
    say_error "Input file not found or not readable: ${INPUT_CSV}"
    exit 1
fi

say_info "Starting anonymization process..."
say_info "Input file: ${INPUT_CSV}"
say_info "Output file: ${OUTPUT_CSV}"
say_info "Mapping file: ${MAPPING_FILE}"
if [[ -s "${MAPPING_FILE}" ]]; then
    say_info "Reusing IDs from the existing mapping file"
fi

# ---------------------------------------------------------------------------
# Check the data, then anonymize
# ---------------------------------------------------------------------------

say_info "Detecting columns and checking sample data..."
# The exit status is inspected below, so the function runs in a condition.
# shellcheck disable=SC2310
if anonymizer_py check "${INPUT_CSV}"; then
    check_rc=0
else
    check_rc=$?
fi

if [[ "${check_rc}" -eq 2 ]]; then
    say_warn "The data check found problems (see above)"
    if [[ "${ASSUME_YES}" -eq 1 ]]; then
        say_info "Continuing because --yes was given"
    elif [[ -t 0 ]]; then
        read -r -p "Continue with anonymization anyway? (yes/no): " confirm
        if [[ "${confirm}" != "yes" ]]; then
            say_error "Anonymization cancelled"
            exit 1
        fi
        say_info "User confirmed to continue despite warnings"
    else
        say_error "Not running interactively; re-run with --yes to continue anyway"
        exit 1
    fi
elif [[ "${check_rc}" -ne 0 ]]; then
    exit 1
fi

say_info "Processing ${INPUT_CSV}..."
# shellcheck disable=SC2310
if ! RUN_REPORT=$(anonymizer_py run "${INPUT_CSV}" "${OUTPUT_CSV}" "${MAPPING_FILE}" "${JOB_NAMES_MODE}"); then
    say_error "Anonymization failed"
    exit 1
fi
printf '%s\n' "${RUN_REPORT}"

chmod 600 "${MAPPING_FILE}"
say_info "Mapping file written with restricted permissions (600)"

# From the report: counting lines would be wrong for JSON and for quoted newlines
OUTPUT_ROWS=$(sed -n 's/^Rows written: //p' <<< "${RUN_REPORT}")
log_anonymization "${INPUT_CSV}" "${OUTPUT_CSV}" "${OUTPUT_ROWS}"

echo ""
say_warn "SECURITY REMINDER:"
say_warn "  1. The mapping file (${MAPPING_FILE}) allows de-anonymization"
say_warn "  2. Keep it admin-only (it is written with chmod 600)"
say_warn "  3. Reuse the same mapping file for files you want to join"
say_warn "  4. Consider encrypting it when not in use: gpg -c ${MAPPING_FILE}"
say_warn "  5. Do NOT share the mapping file with the anonymized data"

echo ""
say_info "Sample of anonymized data (first 5 rows):"
head -n 6 "${OUTPUT_CSV}"

exit 0
