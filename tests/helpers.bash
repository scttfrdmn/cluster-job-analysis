# Shared helpers for all bats test files

REPO_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
FIXTURES="${REPO_ROOT}/tests/fixtures"

# Source the script under test from the repo root
load_validation() {
    source "${REPO_ROOT}/validation.sh"
}

# Module in lib/sjexport that replaced the Nth embedded Python block of a script.
sje_module_for() {
    case "$1:$2" in
        export_with_users.sh:1) echo slurm_jobs ;;
        export_slurm_cluster_config.sh:1) echo slurm_config ;;
        export_slurm_cluster_config.sh:2) echo slurm_config_summary ;;
        export_lsf_comprehensive.sh:1) echo lsf_jobs ;;
        export_lsf_data.sh:1) echo lsf_jobs_basic ;;
        export_lsf_cluster_config.sh:1) echo lsf_config ;;
        export_lsf_cluster_config.sh:2) echo lsf_config_summary ;;
        export_pbs_comprehensive.sh:1) echo pbs_jobs ;;
        export_pbs_data.sh:1) echo pbs_jobs_basic ;;
        export_pbs_cluster_config.sh:1) echo pbs_config ;;
        export_pbs_cluster_config.sh:2) echo pbs_config_summary ;;
        export_uge_comprehensive.sh:1) echo uge_jobs ;;
        export_uge_data.sh:1) echo uge_jobs_basic ;;
        export_uge_cluster_config.sh:1) echo uge_config ;;
        export_uge_cluster_config.sh:2) echo uge_config_summary ;;
        export_htcondor_data.sh:1) echo htcondor_jobs ;;
        export_cluster_configs_all.sh:1) echo slurm_config ;;
        export_cluster_configs_all.sh:2) echo bundle_uge_config ;;
        export_cluster_configs_all.sh:3) echo bundle_pbs_config ;;
        export_cluster_configs_all.sh:4) echo bundle_lsf_config ;;
        anonymize_cluster_data.sh:1) echo anonymize ;;
        *) return 1 ;;
    esac
}

# Run a lib/sjexport module the way the scripts do, with fixture files in
# place of real scheduler output.
# Usage: run_module <module> [args...]
run_module() {
    python3 -I -B "${REPO_ROOT}/lib/sje.py" "$@"
}

# Run the module behind a script's Nth Python step (the scripts used to embed
# these as heredocs).
# Usage: run_python_block <script> <block_number> [args...]
run_python_block() {
    local script="$1"
    local block_num="${2:-1}"
    shift 2
    local module
    if ! module=$(sje_module_for "${script}" "${block_num}"); then
        echo "No module for ${script} block ${block_num}" >&2
        return 1
    fi
    run_module "${module}" "$@"
}

# Usage: run_python_parser <script> [args...]   (the script's first step)
run_python_parser() {
    local script="$1"
    shift
    run_python_block "${script}" 1 "$@"
}

# Assert a CSV output file has exactly N data rows (not counting header)
assert_csv_rows() {
    local file="$1"
    local expected="$2"
    local actual
    actual=$(tail -n +2 "${file}" | grep -c '.' || true)
    if [[ "${actual}" -ne "${expected}" ]]; then
        echo "Expected ${expected} rows in ${file}, got ${actual}" >&2
        return 1
    fi
}

# Assert a CSV field value in a specific row and column by name.
# Uses Python's csv module to handle values that contain commas.
assert_csv_field() {
    local file="$1"
    local row="$2"      # 1-based data row (not counting header)
    local col_name="$3"
    local expected="$4"

    local actual
    actual=$(python3 - "${file}" "${row}" "${col_name}" << 'PYEOF'
import csv, sys
path, row, col = sys.argv[1], int(sys.argv[2]), sys.argv[3]
with open(path) as f:
    reader = csv.DictReader(f)
    rows = list(reader)
if col not in reader.fieldnames:
    print(f"NOTFOUND:{col}", end="")
    sys.exit(1)
if row > len(rows):
    print(f"ROWMISSING:{row}", end="")
    sys.exit(1)
print(rows[row - 1].get(col, ""), end="")
PYEOF
)
    local rc=$?
    if [[ ${rc} -ne 0 ]]; then
        echo "${actual}" >&2
        return 1
    fi
    if [[ "${actual}" != "${expected}" ]]; then
        echo "Row ${row}, col '${col_name}': expected '${expected}', got '${actual}'" >&2
        return 1
    fi
}

# ---------------------------------------------------------------------------
# Mock scheduler commands that check their arguments the way the real ones do,
# so a wrong flag or date format fails the test instead of passing silently.
# Each appends its arguments to $dir/<command>.args.
# ---------------------------------------------------------------------------

# install_mock_qacct <dir> [fixture]
# Real qacct takes -b/-e as [[CC]YY]MMDDhhmm[.SS] and prints per-job records
# only with -j; without it, a usage summary.
install_mock_qacct() {
    local dir="$1" fixture="${2:-${FIXTURES}/uge/qacct.txt}"
    mkdir -p "${dir}"
    cat > "${dir}/qacct" <<MOCK
#!/bin/bash
echo "\$*" >> "${dir}/qacct.args"
per_job=0
while [[ \$# -gt 0 ]]; do
    case "\$1" in
        -b|-e)
            if [[ ! "\$2" =~ ^([0-9]{2})?([0-9]{2})?[0-9]{8}(\.[0-9]{2})?\$ ]]; then
                echo "error: wrong time format \"\$2\"" >&2
                exit 1
            fi
            shift 2 ;;
        -j) per_job=1; shift ;;
        *) echo "error: unknown option \"\$1\"" >&2; exit 1 ;;
    esac
done
if [[ \$per_job -eq 0 ]]; then
    printf 'Total System Usage\n    WALLCLOCK         UTIME         STIME           CPU             MEMORY                 IO                IOW\n'
    exit 0
fi
cat "${fixture}"
MOCK
    chmod +x "${dir}/qacct"
}

# install_mock_bhist <dir> [fixture]
# Prints the fixture only for bhist -C <range> -l -u all -n 0, the call that
# covers every user and every event log file. Without -u all it prints nothing
# (the caller has no jobs); without -n 0 it prints nothing (rotated logs).
install_mock_bhist() {
    local dir="$1" fixture="${2:-${FIXTURES}/lsf/bhist_l.txt}"
    mkdir -p "${dir}"
    cat > "${dir}/bhist" <<MOCK
#!/bin/bash
echo "\$*" >> "${dir}/bhist.args"
echo "LSB_DISPLAY_YEAR=\${LSB_DISPLAY_YEAR:-}" >> "${dir}/bhist.env"
all_users=0 all_logs=0
while [[ \$# -gt 0 ]]; do
    case "\$1" in
        -C) [[ "\$2" == *,* ]] || { echo "bhist: bad time interval" >&2; exit 1; }; shift 2 ;;
        -u) [[ "\$2" == all ]] && all_users=1; shift 2 ;;
        -n) [[ "\$2" == 0 ]] && all_logs=1; shift 2 ;;
        -l) shift ;;
        *) echo "bhist: unknown option \$1" >&2; exit 1 ;;
    esac
done
if [[ \$all_users -eq 1 && \$all_logs -eq 1 ]]; then
    cat "${fixture}"
fi
MOCK
    chmod +x "${dir}/bhist"
}
