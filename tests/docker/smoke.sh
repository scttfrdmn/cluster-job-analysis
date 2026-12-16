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

smoke() {
    local scheduler="$1"
    local work
    work=$(mktemp -d)
    echo "== ${scheduler} (in ${work})"
    (
        cd "${work}"
        export PATH="${DOCKER_DIR}/mock-bin/${scheduler}:${PATH}"
        case "${scheduler}" in
            slurm)
                run_exporter export_with_users.sh 2024-01-15 2024-01-15 && check_csv 'slurm_jobs_with_users_*.csv'
                run_exporter export_slurm_cluster_config.sh && check_csv 'slurm_cluster_config_*.csv'
                anonymize 'slurm_jobs_with_users_*.csv'
                ;;
            lsf)
                run_exporter export_lsf_comprehensive.sh 2024/01/15 2024/01/15 && check_csv 'lsf_jobs_with_users_*.csv'
                rm -f lsf_jobs_with_users_*
                run_exporter export_lsf_data.sh 2024/01/15 2024/01/15 && check_csv 'lsf_jobs_with_users_*.csv'
                run_exporter export_lsf_cluster_config.sh && check_csv 'lsf_cluster_config_*.csv'
                anonymize 'lsf_jobs_with_users_*.csv'
                ;;
            pbs)
                export PBS_ACCT_DIR="${FIXTURES}/pbs"
                run_exporter export_pbs_comprehensive.sh 20240115 20240115 && check_csv 'pbs_jobs_with_users_*.csv'
                rm -f pbs_jobs_with_users_*
                run_exporter export_pbs_data.sh 20240115 20240115 && check_csv 'pbs_jobs_*.csv'
                run_exporter export_pbs_cluster_config.sh && check_csv 'pbs_cluster_config_*.csv'
                anonymize 'pbs_jobs_*.csv'
                ;;
            uge)
                run_exporter export_uge_comprehensive.sh 01/15/2024 01/15/2024 && check_csv 'uge_jobs_with_users_*.csv'
                rm -f uge_jobs_with_users_*
                run_exporter export_uge_data.sh 01/15/2024 01/15/2024 && check_csv 'uge_jobs_*.csv'
                run_exporter export_uge_cluster_config.sh && check_csv 'uge_cluster_config_*.csv'
                anonymize 'uge_jobs_*.csv'
                ;;
            htcondor)
                run_exporter export_htcondor_data.sh 30 && check_csv 'htcondor_jobs_with_users_*.csv'
                anonymize 'htcondor_jobs_with_users_*.csv'
                ;;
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
