#!/usr/bin/env bats
# su_report.sh: service units from a job export (#11)

load helpers.bash

setup() {
    TEST_DIR=$(mktemp -d)
    cd "$TEST_DIR"
    export SECURITY_LOG="$TEST_DIR/security.log"
    MOCK_BIN="$TEST_DIR/mock_bin"
    mkdir -p "$MOCK_BIN"
    printf '#!/bin/bash\ncat "%s"\n' "$FIXTURES/slurm/sacct_parsable2.txt" > "$MOCK_BIN/sacct"
    chmod +x "$MOCK_BIN/sacct"
    umask 022
}

teardown() {
    cd /
    rm -rf "$TEST_DIR"
}

file_mode() {
    stat -c '%a' "$1" 2>/dev/null || stat -f '%Lp' "$1"
}

# slurm_export [options]: a SLURM job export of the fixture; prints its name
slurm_export() {
    env PATH="$MOCK_BIN:$PATH" bash "$REPO_ROOT/export_with_users.sh" "$@" 2024-01-15 2024-01-15 > /dev/null 2>&1
    ls slurm_jobs_with_users_*.* | grep -v sha256
}

# cell <csv> <key column> <key> <column>: one value from a CSV
cell() {
    python3 -I - "$@" <<'PY'
import csv, sys
path, key_col, key, col = sys.argv[1:]
for row in csv.DictReader(open(path, newline='')):
    if row[key_col] == key:
        print(row[col])
        break
PY
}

su_report() {
    run bash "$REPO_ROOT/su_report.sh" "$@"
}

@test "su_report: core-hours per job and summaries, owner-only with checksums" {
    jobs=$(slurm_export)
    su_report "$jobs" out
    [ "$status" -eq 0 ] || { echo "$output"; return 1; }
    # Job 1001: 16 CPUs for 8118 seconds
    [ "$(cell out_su.csv job_id 1001 core_hours)" = 36.08 ]
    [ "$(cell out_su.csv job_id 1001 su)" = 36.08 ]
    [ "$(cell out_su.csv job_id 1001 su_weight)" = 1 ]
    for f in out_su.csv out_su_by_user.csv out_su_by_account.csv out_su_by_partition.csv; do
        [ "$(file_mode "$f")" = 600 ] || { echo "$f is $(file_mode "$f")"; return 1; }
        [ "$(file_mode "$f.sha256")" = 600 ]
    done
    [ ! -e out_su_by_queue.csv ]
    grep -q 'Export started: scheduler=su_report' "$SECURITY_LOG"
    grep -qE 'Export completed: scheduler=su_report records=[1-9]' "$SECURITY_LOG"
    # Every job is counted once in each summary
    jobs_total=$(( $(wc -l < out_su.csv) - 1 ))
    summed=$(python3 -I -c 'import csv, sys; print(sum(int(r["jobs"]) for r in csv.DictReader(open(sys.argv[1]))))' out_su_by_user.csv)
    [ "$summed" = "$jobs_total" ]
}

@test "su_report: the default prefix is the input's name" {
    jobs=$(slurm_export)
    su_report "$jobs"
    [ "$status" -eq 0 ]
    [ -f "${jobs%.csv}_su.csv" ] && [ -f "${jobs%.csv}_su_by_user.csv" ]
}

@test "su_report: weights by partition and a custom formula" {
    jobs=$(slurm_export)
    printf '[model]\ntype = custom\n[weights]\ngpu = 10\n[custom]\nformula = core_hours + 4 * gpu_hours\n' > su.ini
    su_report --config su.ini --by partition "$jobs" w
    [ "$status" -eq 0 ] || { echo "$output"; return 1; }
    [[ "$output" == *"SU = custom: core_hours + 4 * gpu_hours x weight (default 1; gpu=10)"* ]]
    # Job 1001: (36.08 core-hours + 4 x 4.51 GPU-hours) x 10
    [ "$(cell w_su.csv job_id 1001 su)" = 541.2 ]
    [ "$(cell w_su.csv job_id 1001 su_weight)" = 10 ]
    [ -f w_su_by_partition.csv ] && [ ! -f w_su_by_user.csv ]
}

@test "su_report: --period splits the summaries by when jobs ended" {
    jobs=$(slurm_export)
    su_report --period month --by user "$jobs" p
    [ "$status" -eq 0 ]
    head -1 p_su_by_user.csv | grep -q '^month,user,jobs,'
    grep -q '^2024-01,alice,' p_su_by_user.csv
}

@test "su_report: JSON Lines in, JSON Lines out" {
    jobs=$(slurm_export --format jsonl)
    [[ "$jobs" == *.jsonl ]]
    su_report "$jobs" j
    [ "$status" -eq 0 ] || { echo "$output"; return 1; }
    [ -f j_su.jsonl ] && [ -f j_su_by_user.csv ]
    python3 -I -c 'import json, sys; r = [json.loads(l) for l in open(sys.argv[1])]; assert r and "su" in r[0]' j_su.jsonl
}

@test "su_report: a formula that isn't arithmetic is refused before anything is read" {
    jobs=$(slurm_export)
    for formula in "__import__('os').system('touch pwned')" "open('/etc/passwd').read()" \
            "cpus ** 999999" "[c for c in ().__class__.__bases__]"; do
        printf '[model]\ntype = custom\n[custom]\nformula = %s\n' "$formula" > evil.ini
        su_report --config evil.ini "$jobs" e
        [ "$status" -ne 0 ] || { echo "accepted: $formula"; return 1; }
        [[ "$output" == *"[custom] formula"* ]]
    done
    [ ! -e pwned ]
    [ -z "$(ls e_su* 2>/dev/null)" ]
}

@test "su_report: bad options and paths are rejected and logged" {
    jobs=$(slurm_export)
    su_report --frob "$jobs"
    [ "$status" -ne 0 ]
    su_report --by 'user;id' "$jobs"
    [ "$status" -ne 0 ]
    grep -q 'Validation failed: type=su_by' "$SECURITY_LOG"
    su_report --by owner "$jobs"
    [ "$status" -ne 0 ]
    [[ "$output" == *"--by: expected"* ]]
    su_report --period year "$jobs"
    [ "$status" -ne 0 ]
    grep -q 'Validation failed: type=su_period' "$SECURITY_LOG"
    su_report ../../etc/passwd
    [ "$status" -ne 0 ]
    grep -q 'Validation failed: type=input' "$SECURITY_LOG"
    su_report "$jobs" 'out;id'
    [ "$status" -ne 0 ]
    su_report --config missing.ini "$jobs"
    [ "$status" -ne 0 ]
    su_report missing.csv
    [ "$status" -ne 0 ]
    su_report
    [ "$status" -ne 0 ]
}

@test "su_report: never replaces its input" {
    printf 'user,cpus,walltime_used\nu,1,3600\n' > x_su.csv
    su_report x_su.csv x
    [ "$status" -ne 0 ]
    [[ "$output" == *"would replace the input"* ]]
    [ "$(cat x_su.csv)" = "$(printf 'user,cpus,walltime_used\nu,1,3600')" ]
}

@test "su_report: summaries anonymize with the job export's mapping, and IDs match" {
    jobs=$(slurm_export)
    su_report "$jobs" r
    [ "$status" -eq 0 ]
    run bash "$REPO_ROOT/anonymize_cluster_data.sh" --yes r_su.csv anon_jobs.csv map.json
    [ "$status" -eq 0 ] || { echo "$output"; return 1; }
    [[ "$output" == *"can be shared for analysis"* ]]
    run bash "$REPO_ROOT/anonymize_cluster_data.sh" --yes r_su_by_user.csv anon_by_user.csv map.json
    [ "$status" -eq 0 ]
    [[ "$output" == *"can be shared for analysis"* ]]
    id=$(cell anon_jobs.csv job_id 1001 user)
    [[ "$id" =~ ^user_[0-9]{4}$ ]]
    grep -q "^${id}," anon_by_user.csv
    run grep -c alice anon_by_user.csv
    [ "$output" = 0 ]
}

@test "su_report: runs on an anonymized export" {
    jobs=$(slurm_export)
    run bash "$REPO_ROOT/anonymize_cluster_data.sh" --yes "$jobs" anon.csv map.json
    su_report anon.csv a
    [ "$status" -eq 0 ]
    grep -q '^user_0001,' a_su_by_user.csv
}
