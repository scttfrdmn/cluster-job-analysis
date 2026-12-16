#!/bin/bash
#
# End-to-end smoke test: run one scheduler's exporters against the mock
# commands in tests/docker/mock-bin/<scheduler>, then anonymize the output.
# Used by the Docker environment (docker compose run --rm <scheduler>) and
# the CI scheduler matrix.
#
# Usage: tests/docker/smoke.sh slurm|lsf|pbs|uge|htcondor|all
#

set -euo pipefail

DOCKER_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REPO_DIR="$(cd "${DOCKER_DIR}/../.." && pwd)"
FIXTURES="${REPO_DIR}/tests/fixtures"

usage() {
    echo "Usage: $0 slurm|lsf|pbs|uge|htcondor|all" >&2
    exit 2
}

FAILURES=0

fail() {
    echo "  FAIL: $*" >&2
    FAILURES=$((FAILURES + 1))
}

file_mode() {
    stat -c '%a' "$1" 2>/dev/null || stat -f '%Lp' "$1"
}

# check_csv <glob>: one CSV matching, with a header and at least one row,
# owner-only, with its checksum
check_csv() {
    local csv
    csv=$(compgen -G "$1" | head -1 || true)
    if [[ -z "${csv}" ]]; then
        fail "no file matching $1"
        return 1
    fi
    local rows
    rows=$(($(wc -l < "${csv}") - 1))
    if (( rows < 1 )); then
        fail "${csv} has no data rows"
    fi
    if [[ "$(file_mode "${csv}")" != "600" ]]; then
        fail "${csv} is mode $(file_mode "${csv}"), not 600"
    fi
    if [[ ! -f "${csv}.sha256" ]]; then
        fail "${csv} has no checksum"
    fi
    echo "  ok: ${csv} (${rows} rows)"
}

# run_exporter <script> [args...]
run_exporter() {
    local script="$1"
    shift
    echo "- ${script} $*"
    if ! bash "${REPO_DIR}/${script}" "$@" < /dev/null > "${script}.log" 2>&1; then
        fail "${script} exited non-zero; its output:"
        sed 's/^/    /' "${script}.log" >&2
        return 1
    fi
}

# anonymize <csv glob>: the anonymized copy has as many rows as the original
anonymize() {
    local csv
    csv=$(compgen -G "$1" | head -1 || true)
    [[ -n "${csv}" ]] || return 0
    echo "- anonymize_cluster_data.sh ${csv}"
    if ! bash "${REPO_DIR}/anonymize_cluster_data.sh" --yes "${csv}" "anon_${csv}" mapping.json \
            > anonymize.log 2>&1; then
        fail "anonymizing ${csv} failed; its output:"
        sed 's/^/    /' anonymize.log >&2
        return 1
    fi
    if [[ "$(wc -l < "${csv}")" != "$(wc -l < "anon_${csv}")" ]]; then
        fail "anon_${csv} has a different number of lines"
    fi
    echo "  ok: anon_${csv}"
}

# check_su <csv glob>: su_report.sh on the export gives SUs for at least one job
# and a summary by user
check_su() {
    local csv
    csv=$(compgen -G "$1" | grep -v '_su' | head -1 || true)
    [[ -n "${csv}" ]] || return 0
    echo "- su_report.sh ${csv}"
    if ! bash "${REPO_DIR}/su_report.sh" "${csv}" su > su.log 2>&1; then
        fail "su_report.sh on ${csv} failed; its output:"
        sed 's/^/    /' su.log >&2
        return 1
    fi
    if ! python3 -I -c 'import csv, sys; assert any(r["su"] for r in csv.DictReader(open(sys.argv[1])))' \
            su_su.csv; then
        fail "su_su.csv has no job with an SU"
    fi
    [[ -f su_su_by_user.csv ]] || fail "no su_su_by_user.csv"
    echo "  ok: su_su.csv, $(compgen -G 'su_su_by_*.csv' | grep -vc sha256) summaries"
}

# check_jsonl <script> <glob>: after <script> --incremental --format jsonl,
# one JSON Lines file matching, every line an object, owner-only, with its
# checksum and the script's state file
check_jsonl() {
    local script="$1" out state
    out=$(compgen -G "$2" | head -1 || true)
    state="${script%.sh}_state.json"
    if [[ -z "${out}" ]]; then
        fail "no file matching $2"
        return 1
    fi
    if compgen -G "${2%.jsonl}.csv" > /dev/null; then
        fail "the CSV was left next to ${out}"
    fi
    if ! python3 -I -c 'import json, sys; assert all(isinstance(json.loads(l), dict) for l in open(sys.argv[1]))' \
            "${out}"; then
        fail "${out} is not JSON Lines"
    fi
    for f in "${out}" "${out}.sha256" "${state}"; do
        if [[ ! -f "${f}" ]]; then
            fail "no ${f}"
        elif [[ "$(file_mode "${f}")" != "600" ]]; then
            fail "${f} is mode $(file_mode "${f}"), not 600"
        fi
    done
    echo "  ok: ${out} ($(wc -l < "${out}" | tr -d ' ') records), ${state}"
}

# Each scheduler runs in a subshell, so its cd and PATH stay there. Its
# FAILURES count is its own (SC2030/SC2031): it leaves as the exit status and
# is added to the total.
# shellcheck disable=SC2030,SC2031
smoke() {
    local scheduler="$1"
    local work
    work=$(mktemp -d)
    echo "== ${scheduler} (in ${work})"
    (
        FAILURES=0  # this scheduler's own count, added to the total below
        cd "${work}"
        export PATH="${DOCKER_DIR}/mock-bin/${scheduler}:${PATH}"
        case "${scheduler}" in
            slurm)
                run_exporter export_with_users.sh 2024-01-15 2024-01-15 && check_csv 'slurm_jobs_with_users_*.csv'
                run_exporter export_slurm_cluster_config.sh && check_csv 'slurm_cluster_config_*.csv'
                anonymize 'slurm_jobs_with_users_*.csv'
                check_su 'slurm_jobs_with_users_*.csv'
                run_exporter export_with_users.sh --incremental --format jsonl 2024-01-15 2024-01-15 \
                    && check_jsonl export_with_users.sh 'slurm_jobs_with_users_*.jsonl'
                ;;
            lsf)
                run_exporter export_lsf_comprehensive.sh 2024/01/15 2024/01/15 && check_csv 'lsf_jobs_with_users_*.csv'
                check_su 'lsf_jobs_with_users_*.csv'
                rm -f lsf_jobs_with_users_*
                run_exporter export_lsf_data.sh 2024/01/15 2024/01/15 && check_csv 'lsf_jobs_with_users_*.csv'
                run_exporter export_lsf_cluster_config.sh && check_csv 'lsf_cluster_config_*.csv'
                anonymize 'lsf_jobs_with_users_*.csv'
                run_exporter export_lsf_comprehensive.sh --incremental --format jsonl 2024/01/15 2024/01/15 \
                    && check_jsonl export_lsf_comprehensive.sh 'lsf_jobs_with_users_*.jsonl'
                ;;
            pbs)
                export PBS_ACCT_DIR="${FIXTURES}/pbs"
                run_exporter export_pbs_comprehensive.sh 20240115 20240115 && check_csv 'pbs_jobs_with_users_*.csv'
                check_su 'pbs_jobs_with_users_*.csv'
                rm -f pbs_jobs_with_users_*
                run_exporter export_pbs_data.sh 20240115 20240115 && check_csv 'pbs_jobs_*.csv'
                run_exporter export_pbs_cluster_config.sh && check_csv 'pbs_cluster_config_*.csv'
                anonymize 'pbs_jobs_*.csv'
                run_exporter export_pbs_comprehensive.sh --incremental --format jsonl 20240115 20240115 \
                    && check_jsonl export_pbs_comprehensive.sh 'pbs_jobs_with_users_*.jsonl'
                ;;
            uge)
                run_exporter export_uge_comprehensive.sh 01/15/2024 01/15/2024 && check_csv 'uge_jobs_with_users_*.csv'
                check_su 'uge_jobs_with_users_*.csv'
                rm -f uge_jobs_with_users_*
                run_exporter export_uge_data.sh 01/15/2024 01/15/2024 && check_csv 'uge_jobs_*.csv'
                run_exporter export_uge_cluster_config.sh && check_csv 'uge_cluster_config_*.csv'
                anonymize 'uge_jobs_*.csv'
                run_exporter export_uge_comprehensive.sh --incremental --format jsonl 01/15/2024 01/15/2024 \
                    && check_jsonl export_uge_comprehensive.sh 'uge_jobs_with_users_*.jsonl'
                ;;
            htcondor)
                run_exporter export_htcondor_data.sh 30 && check_csv 'htcondor_jobs_with_users_*.csv'
                anonymize 'htcondor_jobs_with_users_*.csv'
                check_su 'htcondor_jobs_with_users_*.csv'
                run_exporter export_htcondor_data.sh --incremental --format jsonl 30 \
                    && check_jsonl export_htcondor_data.sh 'htcondor_jobs_with_users_*.jsonl'
                ;;
            *) fail "unknown scheduler ${scheduler}" ;;
        esac
        exit "${FAILURES}"
    ) || FAILURES=$((FAILURES + $?))
    rm -rf "${work}"
}

case "${1:-}" in
    slurm|lsf|pbs|uge|htcondor) smoke "$1" ;;
    all) for s in slurm lsf pbs uge htcondor; do smoke "${s}"; done ;;
    *) usage ;;
esac

if (( FAILURES > 0 )); then
    echo "${FAILURES} check(s) failed" >&2
    exit 1
fi
echo "All checks passed"
