#!/usr/bin/env bats
# Integration tests: run export scripts end-to-end with mocked scheduler commands.
# Scheduler binaries are replaced with shell functions that return fixture data.

load helpers.bash

setup() {
    TEST_DIR=$(mktemp -d)
    # Run all scripts from a temp working directory so output CSVs land there
    cd "$TEST_DIR"

    # Copy required library files into the working directory
    cp "$REPO_ROOT/validation.sh" .
    cp "$REPO_ROOT/security_logging.sh" .

    # Suppress security log writes during tests
    export SECURITY_LOG="$TEST_DIR/test_security.log"
}

teardown() {
    cd "$BATS_TEST_DIRNAME" || return
    rm -rf "$TEST_DIR"
}

# ---------------------------------------------------------------------------
# Helpers to inject mock scheduler commands into PATH
# ---------------------------------------------------------------------------

mock_sacct() {
    local mock_dir="$TEST_DIR/mock_bin"
    mkdir -p "$mock_dir"
    cat > "$mock_dir/sacct" << MOCK
#!/bin/bash
cat "$FIXTURES/slurm/sacct_parsable2.txt"
MOCK
    chmod +x "$mock_dir/sacct"
    export PATH="$mock_dir:$PATH"
}

mock_bhist() {
    install_mock_bhist "$TEST_DIR/mock_bin"
    # bacct doesn't exist in fixture env, so omit it to trigger the fallback
    export PATH="$TEST_DIR/mock_bin:$PATH"
}

mock_bhosts_lshosts() {
    local mock_dir="$TEST_DIR/mock_bin"
    mkdir -p "$mock_dir"
    cat > "$mock_dir/bhosts" << MOCK
#!/bin/bash
if [[ "\$*" == *"-l"* ]]; then
    echo ""   # bhosts -l detail: empty is fine, parser handles it gracefully
else
    cat "$FIXTURES/lsf/bhosts_w.txt"
fi
MOCK
    cat > "$mock_dir/lshosts" << MOCK
#!/bin/bash
cat "$FIXTURES/lsf/lshosts_w.txt"
MOCK
    chmod +x "$mock_dir/bhosts" "$mock_dir/lshosts"
    export PATH="$mock_dir:$PATH"
}

mock_qacct() {
    install_mock_qacct "$TEST_DIR/mock_bin"
    export PATH="$TEST_DIR/mock_bin:$PATH"
}

mock_qstat() {
    # PBS parses accounting files directly; qstat only needs to exist so the
    # script's "which PBS command is available" gate passes.
    local mock_dir="$TEST_DIR/mock_bin"
    mkdir -p "$mock_dir"
    cat > "$mock_dir/qstat" << MOCK
#!/bin/bash
exit 0
MOCK
    chmod +x "$mock_dir/qstat"
    export PATH="$mock_dir:$PATH"
}

mock_condor_history() {
    local mock_dir="$TEST_DIR/mock_bin"
    mkdir -p "$mock_dir"
    cat > "$mock_dir/condor_history" << MOCK
#!/bin/bash
cat "$FIXTURES/htcondor/condor_history.txt"
MOCK
    chmod +x "$mock_dir/condor_history"
    export PATH="$mock_dir:$PATH"
}

# ---------------------------------------------------------------------------
# SLURM: export_with_users.sh
# ---------------------------------------------------------------------------

@test "SLURM export_with_users: runs end-to-end and produces CSV" {
    mock_sacct
    PATH="$TEST_DIR/mock_bin:$PATH" bash "$REPO_ROOT/export_with_users.sh" 2024-01-15 2024-01-15 >/dev/null 2>&1
    csv_file=$(ls slurm_jobs_with_users_*.csv 2>/dev/null | head -1)
    [ -n "$csv_file" ]
    [ -f "$csv_file" ]
}

@test "SLURM export_with_users: output has correct headers" {
    mock_sacct
    PATH="$TEST_DIR/mock_bin:$PATH" bash "$REPO_ROOT/export_with_users.sh" 2024-01-15 2024-01-15 >/dev/null 2>&1
    csv_file=$(ls slurm_jobs_with_users_*.csv 2>/dev/null | head -1)
    header=$(head -1 "$csv_file")
    [[ "$header" == *"user"* ]]
    [[ "$header" == *"gpu_count"* ]]
    [[ "$header" == *"node_type"* ]]
}

@test "SLURM export_with_users: GPU usage from the step rows (#24)" {
    local mock_dir="$TEST_DIR/mock_bin"
    mkdir -p "$mock_dir"
    cat > "$mock_dir/sacct" << MOCK
#!/bin/bash
printf '%s\n' "\$@" > "$TEST_DIR/sacct.args"
cat "$FIXTURES/slurm/sacct_gpu_usage.txt"
MOCK
    chmod +x "$mock_dir/sacct"
    PATH="$mock_dir:$PATH" bash "$REPO_ROOT/export_with_users.sh" 2024-01-15 2024-01-15 >/dev/null 2>&1
    grep -q 'TRESUsageInMax' "$TEST_DIR/sacct.args"
    csv_file=$(ls slurm_jobs_with_users_*.csv | head -1)
    run python3 -I -c '
import csv, sys
for r in csv.DictReader(open(sys.argv[1])):
    print(r["job_id"], r["gpu_util_max"] or "-", r["gpu_mem_max_mb"] or "-")' "$csv_file"
    [ "$status" -eq 0 ]
    [ "$output" = "$(printf '5001 100 38888\n5002 388 144876\n5003 - -\n5004 0 0\n5005 - -')" ]
}

@test "SLURM export_with_users: rejects injection in start date" {
    run bash "$REPO_ROOT/export_with_users.sh" '$(whoami)' 2024-01-15
    [ "$status" -ne 0 ]
}

@test "SLURM export_with_users: rejects invalid date format" {
    run bash "$REPO_ROOT/export_with_users.sh" "2024/01/15" "2024/01/15"
    [ "$status" -ne 0 ]
}

@test "SLURM export_with_users: creates sha256 checksum file" {
    mock_sacct
    PATH="$TEST_DIR/mock_bin:$PATH" bash "$REPO_ROOT/export_with_users.sh" 2024-01-15 2024-01-15 >/dev/null 2>&1
    csv_file=$(ls slurm_jobs_with_users_*.csv 2>/dev/null | head -1)
    [ -f "${csv_file}.sha256" ]
}

# --- Runaway check (#26) and empty ranges (#21) ---------------------------

# mock_slurm_tools <squeue: ok|fail> <PrivateData> <SlurmUser>
mock_slurm_tools() {
    local mock_dir="$TEST_DIR/mock_bin"
    mkdir -p "$mock_dir"
    if [[ "$1" == ok ]]; then
        printf '#!/bin/bash\ncat "%s"\n' "$FIXTURES/slurm/squeue_snapshot.txt" > "$mock_dir/squeue"
    else
        printf '#!/bin/bash\necho "slurm_load_jobs error: Unable to contact slurm controller" >&2\nexit 1\n' > "$mock_dir/squeue"
    fi
    printf '#!/bin/bash\necho "PrivateData             = %s"\necho "SlurmUser               = %s(64030)"\n' "$2" "$3" > "$mock_dir/scontrol"
    chmod +x "$mock_dir/squeue" "$mock_dir/scontrol"
}

run_slurm_export() {
    run env PATH="$TEST_DIR/mock_bin:$PATH" bash "$REPO_ROOT/export_with_users.sh" 2024-01-15 2024-01-15
    csv_file=$(ls slurm_jobs_with_users_*.csv 2>/dev/null | head -1)
}

runaway_of() {
    python3 - "$csv_file" "$1" << 'PYEOF'
import csv, sys
for r in csv.DictReader(open(sys.argv[1])):
    if r['job_id'] == sys.argv[2]:
        print(r['runaway'])
PYEOF
}

@test "SLURM export_with_users: runaway column filled from a squeue snapshot" {
    mock_sacct
    mock_slurm_tools ok none slurm
    run_slurm_export
    [ "$status" -eq 0 ]
    [ "$(runaway_of 2005)" = yes ]
    [ "$(runaway_of 2002)" = no ]
    [ "$(runaway_of 1001)" = no ]
    [[ "$output" == *"Runaway check:"*"flagged as runaway"* ]]
}

@test "SLURM export_with_users: runaway column blank when squeue fails" {
    mock_sacct
    mock_slurm_tools fail none slurm
    run_slurm_export
    [ "$status" -eq 0 ]
    [ -z "$(runaway_of 2005)" ]
    [[ "$output" == *"Runaway check: not run (squeue failed or is not available)"* ]]
}

@test "SLURM export_with_users: runaway column blank when PrivateData hides jobs" {
    [[ "$(id -u)" != "0" ]] || skip "running as root, PrivateData doesn't apply"
    mock_sacct
    mock_slurm_tools ok "accounts,jobs,usage" slurm
    run_slurm_export
    [ "$status" -eq 0 ]
    [ -z "$(runaway_of 2005)" ]
    [[ "$output" == *"PrivateData=jobs hides other users' jobs"* ]]
}

@test "SLURM export_with_users: PrivateData=jobs is fine when running as SlurmUser" {
    mock_sacct
    mock_slurm_tools ok "jobs" "$(id -un)"
    run_slurm_export
    [ "$status" -eq 0 ]
    [ "$(runaway_of 2005)" = yes ]
}

@test "SLURM export_with_users: exporter never calls sacctmgr" {
    ! grep -vE '^[[:space:]]*#' "$REPO_ROOT/export_with_users.sh" | grep -q sacctmgr
}

@test "SLURM export_with_users: empty date range exits 0 with a header-only CSV" {
    mkdir -p "$TEST_DIR/mock_bin"
    printf '#!/bin/bash\ncat "%s"\n' "$FIXTURES/slurm/sacct_empty.txt" > "$TEST_DIR/mock_bin/sacct"
    chmod +x "$TEST_DIR/mock_bin/sacct"
    run_slurm_export
    [ "$status" -eq 0 ]
    [[ "$output" == *"No jobs found in the date range"* ]]
    [[ "$output" == *"Export complete: 0 records in"* ]]
    [ "$(wc -l < "$csv_file" | tr -d ' ')" -eq 1 ]
}

# ---------------------------------------------------------------------------
# LSF: export_lsf_comprehensive.sh
# ---------------------------------------------------------------------------

@test "LSF export_lsf_comprehensive: runs end-to-end and produces CSV" {
    mock_bhist
    run bash "$REPO_ROOT/export_lsf_comprehensive.sh" 2024/01/15 2024/01/15
    [ "$status" -eq 0 ]
    csv_file=$(ls lsf_jobs_with_users_*.csv 2>/dev/null | head -1)
    [ -n "$csv_file" ]
}

@test "LSF export_lsf_comprehensive: rejects injection in start date" {
    mock_bhist
    run bash "$REPO_ROOT/export_lsf_comprehensive.sh" '2024/01/01;whoami' 2024/01/15
    [ "$status" -ne 0 ]
}

@test "LSF export_lsf_comprehensive: rejects SLURM-format date" {
    mock_bhist
    run bash "$REPO_ROOT/export_lsf_comprehensive.sh" "2024-01-15" "2024-01-15"
    [ "$status" -ne 0 ]
}

# ---------------------------------------------------------------------------
# LSF: export_lsf_cluster_config.sh
# ---------------------------------------------------------------------------

@test "LSF export_lsf_cluster_config: runs end-to-end and produces CSV" {
    mock_bhosts_lshosts
    run bash "$REPO_ROOT/export_lsf_cluster_config.sh"
    [ "$status" -eq 0 ]
    csv_file=$(ls lsf_cluster_config_*.csv 2>/dev/null | head -1)
    [ -n "$csv_file" ]
}

@test "LSF export_lsf_cluster_config: output CSV has hostname column" {
    mock_bhosts_lshosts
    bash "$REPO_ROOT/export_lsf_cluster_config.sh" >/dev/null 2>&1
    csv_file=$(ls lsf_cluster_config_*.csv 2>/dev/null | head -1)
    header=$(head -1 "$csv_file")
    [[ "$header" == *"hostname"* ]]
}

# ---------------------------------------------------------------------------
# UGE: export_uge_data.sh
# ---------------------------------------------------------------------------

@test "UGE export_uge_data: runs end-to-end and produces CSV" {
    mock_qacct
    run bash "$REPO_ROOT/export_uge_data.sh" 01/15/2024 01/15/2024
    [ "$status" -eq 0 ]
    csv_file=$(ls uge_jobs_*.csv 2>/dev/null | head -1)
    [ -n "$csv_file" ]
}

@test "UGE export_uge_data: output has user column" {
    mock_qacct
    PATH="$TEST_DIR/mock_bin:$PATH" bash "$REPO_ROOT/export_uge_data.sh" 01/15/2024 01/15/2024 >/dev/null 2>&1
    csv_file=$(ls uge_jobs_*.csv 2>/dev/null | head -1)
    header=$(head -1 "$csv_file")
    [[ "$header" == *"user"* ]]
}

# ---------------------------------------------------------------------------
# SLURM and PBS cluster config exporters (#62)
# ---------------------------------------------------------------------------

# mock_config_command <name> <fixture>: prints the fixture, whatever the arguments
mock_config_command() {
    mkdir -p "$TEST_DIR/mock_bin"
    printf '#!/bin/bash\necho "$*" > "%s/%s.args"\ncat "%s"\n' \
        "$TEST_DIR/mock_bin" "$1" "$2" > "$TEST_DIR/mock_bin/$1"
    chmod +x "$TEST_DIR/mock_bin/$1"
}

@test "SLURM export_slurm_cluster_config: GRES with commas stays in its column" {
    mock_config_command sinfo "$FIXTURES/slurm/sinfo_nodes.txt"
    PATH="$TEST_DIR/mock_bin:$PATH" run bash "$REPO_ROOT/export_slurm_cluster_config.sh"
    [ "$status" -eq 0 ]
    [ "$(cat "$TEST_DIR/mock_bin/sinfo.args")" = '-N --noheader -o %N|%c|%m|%G|%P|%T|%C' ]
    csv_file=$(ls slurm_cluster_config_*.csv | head -1)
    assert_csv_rows "$csv_file" 8
    assert_csv_field "$csv_file" 3 Gres "gpu:a100:4(S:0-1),shard:8"
    assert_csv_field "$csv_file" 3 Partition gpu
    assert_csv_field "$csv_file" 3 State allocated
    [ "$(stat -c %a "$csv_file" 2>/dev/null || stat -f %Lp "$csv_file")" = "600" ]
}

@test "SLURM export_slurm_cluster_config: nodes counted once, partitions per node" {
    mock_config_command sinfo "$FIXTURES/slurm/sinfo_nodes.txt"
    PATH="$TEST_DIR/mock_bin:$PATH" run bash "$REPO_ROOT/export_slurm_cluster_config.sh"
    [ "$status" -eq 0 ]
    [[ "$output" == *"Total Nodes: 6"* ]]
    [[ "$output" == *"Total CPUs: 304"* ]]
    [[ "$output" =~ compute\ +:\ +3\ nodes,\ +192\ CPUs ]]
    [[ "$output" =~ long\ +:\ +2\ nodes,\ +128\ CPUs ]]
}

@test "SLURM export_slurm_cluster_config: a failed sinfo stops the export" {
    mkdir -p "$TEST_DIR/mock_bin"
    printf '#!/bin/bash\necho "slurm_load_partitions: Unable to contact slurm controller" >&2\nexit 1\n' \
        > "$TEST_DIR/mock_bin/sinfo"
    chmod +x "$TEST_DIR/mock_bin/sinfo"
    PATH="$TEST_DIR/mock_bin:$PATH" run bash "$REPO_ROOT/export_slurm_cluster_config.sh"
    [ "$status" -ne 0 ]
    [[ "$output" == *"sinfo failed"* ]]
}

@test "PBS export_pbs_cluster_config: PBS Pro nodes" {
    mock_config_command pbsnodes "$FIXTURES/pbs/pbsnodes.txt"
    PATH="$TEST_DIR/mock_bin:$PATH" run bash "$REPO_ROOT/export_pbs_cluster_config.sh"
    [ "$status" -eq 0 ]
    csv_file=$(ls pbs_cluster_config_*.csv | head -1)
    assert_csv_rows "$csv_file" 5
    assert_csv_field "$csv_file" 1 cpus 32
    assert_csv_field "$csv_file" 1 memory_mb 262144
    assert_csv_field "$csv_file" 1 node_type gpu
    assert_csv_field "$csv_file" 5 state_simplified down
    [[ "$output" == *"Total CPUs: 264"* ]]
}

@test "PBS export_pbs_cluster_config: Torque memory from status, nothing made up" {
    mock_config_command pbsnodes "$FIXTURES/pbs/pbsnodes_torque.txt"
    PATH="$TEST_DIR/mock_bin:$PATH" run bash "$REPO_ROOT/export_pbs_cluster_config.sh"
    [ "$status" -eq 0 ]
    csv_file=$(ls pbs_cluster_config_*.csv | head -1)
    assert_csv_rows "$csv_file" 3
    assert_csv_field "$csv_file" 1 memory_mb 64299
    assert_csv_field "$csv_file" 2 gpus 4
    assert_csv_field "$csv_file" 2 properties "gpu,v100"
    assert_csv_field "$csv_file" 3 memory_mb ""
    assert_csv_field "$csv_file" 3 state_simplified down
}

@test "PBS export_pbs_cluster_config: pbsnodes errors are not read as nodes" {
    mkdir -p "$TEST_DIR/mock_bin"
    printf '#!/bin/bash\necho "pbsnodes: Server has no node list" >&2\ncat "%s"\n' \
        "$FIXTURES/pbs/pbsnodes.txt" > "$TEST_DIR/mock_bin/pbsnodes"
    chmod +x "$TEST_DIR/mock_bin/pbsnodes"
    PATH="$TEST_DIR/mock_bin:$PATH" run bash "$REPO_ROOT/export_pbs_cluster_config.sh"
    [ "$status" -eq 0 ]
    csv_file=$(ls pbs_cluster_config_*.csv | head -1)
    assert_csv_rows "$csv_file" 5
}

# ---------------------------------------------------------------------------
# UGE: export_uge_cluster_config.sh (#55)
# ---------------------------------------------------------------------------

# mock_qhost [text-only]: qhost -xml prints the XML fixture, or fails when
# text-only is given; plain qhost -F prints the text fixture
mock_qhost() {
    local mock_dir="$TEST_DIR/mock_bin"
    mkdir -p "$mock_dir"
    cat > "$mock_dir/qhost" <<EOF
#!/bin/bash
for arg in "\$@"; do
    if [[ "\$arg" == "-xml" ]]; then
        [[ "${1:-}" == "text-only" ]] && exit 1
        cat "$FIXTURES/uge/qhost_F.xml"
        exit 0
    fi
done
cat "$FIXTURES/uge/qhost.txt"
EOF
    chmod +x "$mock_dir/qhost"
}

@test "UGE export_uge_cluster_config: XML gives CPUs, memory in MB and arch" {
    mock_qhost
    PATH="$TEST_DIR/mock_bin:$PATH" run bash "$REPO_ROOT/export_uge_cluster_config.sh"
    [ "$status" -eq 0 ]
    csv_file=$(ls uge_cluster_config_*.csv | head -1)
    assert_csv_rows "$csv_file" 2
    assert_csv_field "$csv_file" 1 hostname gpu-node01.cluster.example.edu
    assert_csv_field "$csv_file" 1 num_proc 32
    assert_csv_field "$csv_file" 1 mem_total_mb 257638
    assert_csv_field "$csv_file" 1 arch lx-amd64
    assert_csv_field "$csv_file" 1 load_avg 12.03
    [[ "$output" == *"Total CPUs: 96"* ]]
}

@test "UGE export_uge_cluster_config: text output read by column name" {
    mock_qhost text-only
    PATH="$TEST_DIR/mock_bin:$PATH" run bash "$REPO_ROOT/export_uge_cluster_config.sh"
    [ "$status" -eq 0 ]
    csv_file=$(ls uge_cluster_config_*.csv | head -1)
    assert_csv_rows "$csv_file" 6
    assert_csv_field "$csv_file" 1 num_proc 32
    assert_csv_field "$csv_file" 1 mem_total_mb 262144
    assert_csv_field "$csv_file" 1 slots_total ""
    run grep -c '^global,' "$csv_file"
    [ "$output" = "0" ]
}

# ---------------------------------------------------------------------------
# HTCondor: export_htcondor_data.sh
# ---------------------------------------------------------------------------

@test "HTCondor export_htcondor_data: runs end-to-end and produces CSV" {
    mock_condor_history
    run bash "$REPO_ROOT/export_htcondor_data.sh"
    [ "$status" -eq 0 ]
    csv_file=$(ls htcondor_jobs_*.csv 2>/dev/null | head -1)
    [ -n "$csv_file" ]
}

@test "HTCondor export_htcondor_data: output has correct headers" {
    mock_condor_history
    bash "$REPO_ROOT/export_htcondor_data.sh" >/dev/null 2>&1
    csv_file=$(ls htcondor_jobs_*.csv 2>/dev/null | head -1)
    header=$(head -1 "$csv_file")
    [[ "$header" == *"user"* ]]
    [[ "$header" == *"job_id"* ]]
    [[ "$header" == *"cpus_req"* ]]
}

# ---------------------------------------------------------------------------
# PBS: export_pbs_data.sh
# ---------------------------------------------------------------------------
# PBS reads accounting files from a directory rather than a mocked binary, so
# the fixture directory is injected via PBS_ACCT_DIR (honored by the script).
# The fixture dir contains an accounting file named 20240115, hence the date
# range below.

@test "PBS export_pbs_data: runs end-to-end and produces CSV" {
    mock_qstat
    run env PBS_ACCT_DIR="$FIXTURES/pbs" bash "$REPO_ROOT/export_pbs_data.sh" 20240115 20240115
    [ "$status" -eq 0 ]
    csv_file=$(ls pbs_jobs_*.csv 2>/dev/null | head -1)
    [ -n "$csv_file" ]
}

@test "PBS export_pbs_data: output CSV has expected header" {
    mock_qstat
    PBS_ACCT_DIR="$FIXTURES/pbs" bash "$REPO_ROOT/export_pbs_data.sh" 20240115 20240115 >/dev/null 2>&1
    csv_file=$(ls pbs_jobs_*.csv 2>/dev/null | head -1)
    header=$(head -1 "$csv_file")
    [[ "$header" == *"user"* ]]
    [[ "$header" == *"job_id"* ]]
    [[ "$header" == *"scheduler"* ]]
}

# ---------------------------------------------------------------------------
# export_cluster_configs_all.sh (#42)
# ---------------------------------------------------------------------------

# mock_command <name> <fixture>: a mock that prints the fixture
mock_command() {
    local mock_dir="$TEST_DIR/mock_bin"
    mkdir -p "$mock_dir"
    printf '#!/bin/bash\ncat "%s"\n' "$2" > "$mock_dir/$1"
    chmod +x "$mock_dir/$1"
}

run_bundle() {
    PATH="$TEST_DIR/mock_bin:$PATH" run bash "$REPO_ROOT/export_cluster_configs_all.sh" < /dev/null
    bundle_dir=$(ls -d "$TEST_DIR"/cluster_configs_* 2>/dev/null | head -1)
}

@test "cluster configs bundle: SLURM GRES with commas stays in its column" {
    mock_command sinfo "$FIXTURES/slurm/sinfo_nodes.txt"
    run_bundle
    [ "$status" -eq 0 ]
    assert_csv_rows "$bundle_dir/slurm_config.csv" 8
    assert_csv_field "$bundle_dir/slurm_config.csv" 3 Gres "gpu:a100:4(S:0-1),shard:8"
    assert_csv_field "$bundle_dir/slurm_config.csv" 3 State allocated
}

@test "cluster configs bundle: UGE hosts parsed from qhost XML" {
    mock_command qhost "$FIXTURES/uge/qhost_F.xml"
    run_bundle
    [ "$status" -eq 0 ]
    assert_csv_rows "$bundle_dir/uge_config.csv" 2
    assert_csv_field "$bundle_dir/uge_config.csv" 1 hostname gpu-node01.cluster.example.edu
    assert_csv_field "$bundle_dir/uge_config.csv" 1 num_proc 32
    assert_csv_field "$bundle_dir/uge_config.csv" 2 mem_total 503.5G
}

@test "cluster configs bundle: PBS nodes parsed from pbsnodes, one row per node" {
    mock_command pbsnodes "$FIXTURES/pbs/pbsnodes.txt"
    run_bundle
    [ "$status" -eq 0 ]
    assert_csv_rows "$bundle_dir/pbs_config.csv" 5
    assert_csv_field "$bundle_dir/pbs_config.csv" 1 hostname gpu-node01
    assert_csv_field "$bundle_dir/pbs_config.csv" 1 cpus 32
    assert_csv_field "$bundle_dir/pbs_config.csv" 1 memory 262144mb
    assert_csv_field "$bundle_dir/pbs_config.csv" 2 state free
}

@test "cluster configs bundle: LSF CPUs from lshosts, job slots from bhosts MAX" {
    mock_command bhosts "$FIXTURES/lsf/bhosts_w.txt"
    mock_command lshosts "$FIXTURES/lsf/lshosts_w.txt"
    run_bundle
    [ "$status" -eq 0 ]
    assert_csv_field "$bundle_dir/lsf_config.csv" 1 hostname gpu-node01
    assert_csv_field "$bundle_dir/lsf_config.csv" 1 status ok
    assert_csv_field "$bundle_dir/lsf_config.csv" 1 cpus 32
    assert_csv_field "$bundle_dir/lsf_config.csv" 1 max_jobs 32
    assert_csv_field "$bundle_dir/lsf_config.csv" 4 cpus 64   # bigmem01
}

@test "cluster configs bundle: LSF without lshosts leaves cpus blank" {
    mock_command bhosts "$FIXTURES/lsf/bhosts_w.txt"
    run_bundle
    [ "$status" -eq 0 ]
    assert_csv_field "$bundle_dir/lsf_config.csv" 1 cpus ""
    assert_csv_field "$bundle_dir/lsf_config.csv" 1 max_jobs 32
}

# ---------------------------------------------------------------------------
# Anonymization: end-to-end with SLURM output
# ---------------------------------------------------------------------------

@test "anonymize: transforms SLURM CSV output correctly" {
    mock_sacct
    PATH="$TEST_DIR/mock_bin:$PATH" bash "$REPO_ROOT/export_with_users.sh" 2024-01-15 2024-01-15 >/dev/null 2>&1
    csv_file=$(ls slurm_jobs_with_users_*.csv 2>/dev/null | head -1)

    run bash "$REPO_ROOT/anonymize_cluster_data.sh" \
        "$csv_file" \
        "$TEST_DIR/anon_out.csv" \
        "$TEST_DIR/mapping.txt"
    [ "$status" -eq 0 ]
    [ -f "$TEST_DIR/anon_out.csv" ]
}

@test "anonymize: mapping file has secure permissions (600)" {
    mock_sacct
    PATH="$TEST_DIR/mock_bin:$PATH" bash "$REPO_ROOT/export_with_users.sh" 2024-01-15 2024-01-15 >/dev/null 2>&1
    csv_file=$(ls slurm_jobs_with_users_*.csv 2>/dev/null | head -1)
    bash "$REPO_ROOT/anonymize_cluster_data.sh" \
        "$csv_file" \
        "$TEST_DIR/anon_out.csv" \
        "$TEST_DIR/mapping.txt" >/dev/null 2>&1
    perms=$(ls -l "$TEST_DIR/mapping.txt" | cut -c1-10)
    [ "$perms" = "-rw-------" ]
}

@test "anonymize: original usernames not present in anonymized output" {
    mock_sacct
    PATH="$TEST_DIR/mock_bin:$PATH" bash "$REPO_ROOT/export_with_users.sh" 2024-01-15 2024-01-15 >/dev/null 2>&1
    csv_file=$(ls slurm_jobs_with_users_*.csv 2>/dev/null | head -1)
    bash "$REPO_ROOT/anonymize_cluster_data.sh" \
        "$csv_file" \
        "$TEST_DIR/anon_out.csv" \
        "$TEST_DIR/mapping.txt" >/dev/null 2>&1
    ! grep -q "^alice," "$TEST_DIR/anon_out.csv"
    ! grep -q ",alice," "$TEST_DIR/anon_out.csv"
}
