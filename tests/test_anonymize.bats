#!/usr/bin/env bats
# Tests for anonymize_cluster_data.sh: which columns are anonymized (#18) and
# how IDs are assigned and reused (#22).

load helpers.bash

ANON_FIXTURES="$FIXTURES/anonymize"

setup() {
    TEST_DIR=$(mktemp -d)
    cd "$TEST_DIR"
    export SECURITY_LOG="$TEST_DIR/test_security.log"
}

teardown() {
    cd "$REPO_ROOT"
    rm -rf "$TEST_DIR"
}

anon() {
    bash "$REPO_ROOT/anonymize_cluster_data.sh" "$@"
}

# Print one column of a CSV, one value per line (handles quoted cells).
csv_column() {
    python3 - "$1" "$2" << 'PYEOF'
import csv, sys
with open(sys.argv[1], newline='') as f:
    for row in csv.DictReader(f):
        print(row[sys.argv[2]])
PYEOF
}

# Print "key_value<TAB>column_value" for every row.
csv_pairs() {
    python3 - "$1" "$2" "$3" << 'PYEOF'
import csv, sys
with open(sys.argv[1], newline='') as f:
    for row in csv.DictReader(f):
        print(f"{row[sys.argv[2]]}\t{row[sys.argv[3]]}")
PYEOF
}

# ---------------------------------------------------------------------------
# #18: identifying columns
# ---------------------------------------------------------------------------

@test "anonymize: no identifying string survives in any column" {
    run anon "$ANON_FIXTURES/jobs_identifying.txt" out.csv map.txt
    [ "$status" -eq 0 ]
    for s in alice bob carol dave pi_smith_chem pi_jones_bio smith_lab_run \
             jones_assay smith_gpu general smith_qos normal smith_resv \
             node001 node002 gpu07 'node['; do
        if grep -qF "$s" out.csv; then
            echo "found '$s' in output" >&2
            return 1
        fi
    done
}

@test "anonymize: account is mapped even when a user column exists" {
    anon "$ANON_FIXTURES/jobs_identifying.txt" out.csv map.txt >/dev/null
    run csv_column out.csv account
    [[ "${lines[0]}" =~ ^account_[0-9]{4}$ ]]
}

@test "anonymize: same account and partition get the same ID on every row" {
    anon "$ANON_FIXTURES/jobs_identifying.txt" out.csv map.txt >/dev/null
    paste <(csv_column "$ANON_FIXTURES/jobs_identifying.txt" account) \
          <(csv_column out.csv account) | sort -u > account_pairs.txt
    # 2 distinct accounts in, exactly 2 distinct (input, output) pairs out
    [ "$(wc -l < account_pairs.txt | tr -d ' ')" -eq 2 ]
    [ "$(cut -f2 account_pairs.txt | sort -u | wc -l | tr -d ' ')" -eq 2 ]

    run csv_column out.csv partition
    # rows 2 and 4 are both partition "general" / "smith_gpu" singletons
    [ "${lines[1]}" = "$(csv_column out.csv partition | sed -n 5p)" ]
    [ "${lines[2]}" = "${lines[3]}" ]
}

@test "anonymize: comma-separated partition list is mapped element by element" {
    anon "$ANON_FIXTURES/jobs_identifying.txt" out.csv map.txt >/dev/null
    run csv_column out.csv partition
    general_id="${lines[1]}"
    smith_id="${lines[2]}"
    [ "${lines[0]}" = "${smith_id},${general_id}" ]
}

@test "anonymize: default partition (sinfo 'compute*') gets the same ID as in job files" {
    # Cluster config from sinfo -N -o "%N,%c,%m,%G,%P,%T,%C": the default
    # partition carries a trailing '*'. The job file from sacct doesn't.
    printf 'NodeName,CPUs,Memory,Gres,Partition,State,CPUAllocation\n' > config.csv
    printf 'node001,48,192000,(null),compute*,idle,0/48/0/48\n' >> config.csv
    printf 'node002,48,192000,gpu:a100:4,gpu,mixed,8/40/0/48\n' >> config.csv
    printf 'user,job_id,partition\nalice,1,compute\nbob,2,gpu\n' > jobs.csv
    anon config.csv config_anon.csv map.txt >/dev/null
    anon jobs.csv jobs_anon.csv map.txt >/dev/null
    run csv_column config_anon.csv Partition
    config_default="${lines[0]}"
    config_gpu="${lines[1]}"
    run csv_column jobs_anon.csv partition
    [[ "${lines[0]}" =~ ^partition_[0-9]+$ ]]
    [ "${config_default}" = "${lines[0]}*" ]
    [ "${config_gpu}" = "${lines[1]}" ]
    run grep -qF compute config_anon.csv
    [ "$status" -ne 0 ]
    # One ID for the default partition, not two.
    python3 -c 'import json,sys; m=json.load(open(sys.argv[1]))["maps"]["partition"]; assert sorted(m) == ["compute", "gpu"], m' map.txt
}

@test "anonymize: default partition mark is kept inside a partition list" {
    printf 'user,job_id,partition\nalice,1,"compute*,gpu"\nbob,2,compute\n' > jobs.csv
    anon jobs.csv out.csv map.txt >/dev/null
    run csv_column out.csv partition
    [[ "${lines[1]}" =~ ^partition_[0-9]+$ ]]
    [[ "${lines[0]}" =~ ^${lines[1]}\*,partition_[0-9]+$ ]]
}

@test "anonymize: job_name is blank by default" {
    anon "$ANON_FIXTURES/jobs_identifying.txt" out.csv map.txt >/dev/null
    [ "$(csv_column out.csv job_name | wc -l | tr -d ' ')" -eq 5 ]
    [ -z "$(csv_column out.csv job_name | tr -d '\n')" ]
}

@test "anonymize: --job-names hash links same user and name, separates users" {
    anon --job-names hash "$ANON_FIXTURES/jobs_identifying.txt" out.csv map.txt >/dev/null
    run csv_column out.csv job_name
    # rows 1 and 3: alice/smith_lab_run; row 4: carol/smith_lab_run
    [[ "${lines[0]}" =~ ^job_[0-9a-f]{16}$ ]]
    [ "${lines[0]}" = "${lines[2]}" ]
    [ "${lines[0]}" != "${lines[3]}" ]
}

@test "anonymize: --job-names keep passes names through and withholds the safe line" {
    run anon --job-names keep "$ANON_FIXTURES/jobs_identifying.txt" out.csv map.txt
    [ "$status" -eq 0 ]
    grep -qF smith_lab_run out.csv
    [[ "$output" == *"passed through unchanged and may contain identifying data: job_name"* ]]
    [[ "$output" != *"can be shared for analysis"* ]]
}

@test "anonymize: rejects an unknown --job-names mode" {
    run anon --job-names maybe "$ANON_FIXTURES/jobs_identifying.txt" out.csv map.txt
    [ "$status" -ne 0 ]
    [ ! -f out.csv ]
}

@test "anonymize: safe line printed when every column is known" {
    run anon "$ANON_FIXTURES/jobs_identifying.txt" out.csv map.txt
    [[ "$output" == *"No identifying columns were passed through"* ]]
    [[ "$output" != *"WARNING: these columns"* ]]
}

@test "anonymize: every column written by a job exporter is reviewed" {
    local script
    for script in "$REPO_ROOT"/export_with_users.sh "$REPO_ROOT"/export_*_data.sh "$REPO_ROOT"/export_*_comprehensive.sh; do
        python3 - "$script" > in.csv << 'PY'
import re
import sys
text = open(sys.argv[1]).read()
block = re.search(r"fieldnames\s*=\s*\[(.*?)\]", text, re.S)
columns = re.findall(r"'([^']+)'", block.group(1))
print(','.join(columns))
print(','.join('' for _ in columns))
PY
        rm -f out.csv map.txt
        run anon --yes in.csv out.csv map.txt
        echo "$script: $output"
        [ "$status" -eq 0 ]
        [[ "$output" != *"not reviewed"* ]]
    done
}

@test "anonymize: unreviewed column is named and suppresses the safe line" {
    printf 'user,job_id,project_code\nalice,1,smith-grant-42\n' > in.csv
    run anon in.csv out.csv map.txt
    [ "$status" -eq 0 ]
    [[ "$output" == *"project_code"*"PASSED THROUGH UNCHANGED - not reviewed"* ]]
    [[ "$output" == *"may contain identifying data: project_code"* ]]
    [[ "$output" != *"can be shared for analysis"* ]]
}

@test "anonymize: real names are not printed to stdout" {
    run anon "$ANON_FIXTURES/jobs_identifying.txt" out.csv map.txt
    [ "$status" -eq 0 ]
    [[ "$output" != *alice* ]]
    [[ "$output" != *pi_smith_chem* ]]
}

# ---------------------------------------------------------------------------
# #22: stable IDs, host lists, label format
# ---------------------------------------------------------------------------

@test "anonymize: two files in different row order give the same IDs with one mapping" {
    anon "$ANON_FIXTURES/order_a.txt" a.csv map.txt >/dev/null
    anon "$ANON_FIXTURES/order_b.txt" b.csv map.txt >/dev/null
    for col in user group account nodelist; do
        # job_id N in file A is the same person/host as job_id 1N in file B
        csv_pairs a.csv job_id "$col" | sort > a_pairs.txt
        csv_pairs b.csv job_id "$col" | sed 's/^1//' | sort | grep -v '^4' > b_pairs.txt
        diff a_pairs.txt b_pairs.txt
    done
}

@test "anonymize: reused mapping appends new names after existing IDs" {
    anon "$ANON_FIXTURES/order_a.txt" a.csv map.txt >/dev/null
    anon "$ANON_FIXTURES/order_b.txt" b.csv map.txt >/dev/null
    # erin is new in file B; file A had 3 users
    [ "$(csv_pairs b.csv job_id user | grep '^14' | cut -f2)" = "user_0004" ]
}

@test "anonymize: IDs don't depend on row order even without a shared mapping" {
    anon "$ANON_FIXTURES/order_a.txt" a.csv map_a.txt >/dev/null
    { head -1 "$ANON_FIXTURES/order_a.txt"; tail -n +2 "$ANON_FIXTURES/order_a.txt" | sort -r; } > reversed.csv
    anon reversed.csv r.csv map_r.txt >/dev/null
    diff <(csv_pairs a.csv job_id user | sort) <(csv_pairs r.csv job_id user | sort)
}

@test "anonymize: host inside a SLURM hostlist gets the same ID as when alone" {
    printf 'user,job_id,nodelist\nu1,1,node001\nu2,2,node002\nu3,3,"node[001-002],gpu07"\nu4,4,gpu07\n' > in.csv
    anon in.csv out.csv map.txt >/dev/null
    run csv_column out.csv nodelist
    [ "${lines[2]}" = "${lines[0]},${lines[1]},${lines[3]}" ]
}

@test "anonymize: hostlist expansion keeps zero padding and handles several brackets" {
    printf 'user,job_id,nodelist\nu1,1,"rack[1-2]-n[01,03]"\nu2,2,rack2-n03\n' > in.csv
    anon in.csv out.csv map.txt >/dev/null
    run csv_column out.csv nodelist
    IFS=',' read -ra hosts <<< "${lines[0]}"
    [ "${#hosts[@]}" -eq 4 ]
    # rack2-n03 is the last host of the expansion
    [ "${hosts[3]}" = "${lines[1]}" ]
}

@test "anonymize: PBS exec_host keeps its CPU suffixes and separators" {
    printf 'user,job_id,exec_host\nu1,1,node1/0*4+node2/0*4\nu2,2,node2/1\n' > in.csv
    anon in.csv out.csv map.txt >/dev/null
    run csv_column out.csv exec_host
    [[ "${lines[0]}" =~ ^node_[0-9]{4}/0\*4\+node_[0-9]{4}/0\*4$ ]]
    [ "${lines[1]%/1}" = "$(echo "${lines[0]}" | cut -d+ -f2 | cut -d/ -f1)" ]
}

@test "anonymize: 'None assigned' placeholder is kept" {
    anon "$ANON_FIXTURES/jobs_identifying.txt" out.csv map.txt >/dev/null
    run csv_column out.csv nodelist
    [ "${lines[4]}" = "None assigned" ]
}

@test "anonymize: 2,000 groups all get labels matching [a-z]+_[0-9]+" {
    python3 -c "
print('user,group,job_id')
for i in range(2000):
    print(f'u{i},grp{i},{i}')
" > in.csv
    anon in.csv out.csv map.txt >/dev/null
    [ "$(csv_column out.csv group | grep -cvE '^[a-z]+_[0-9]+$')" -eq 0 ]
    [ "$(csv_column out.csv group | sort -u | wc -l | tr -d ' ')" -eq 2000 ]
}

# ---------------------------------------------------------------------------
# Mapping file
# ---------------------------------------------------------------------------

@test "anonymize: mapping file is JSON with permissions 600" {
    anon "$ANON_FIXTURES/order_a.txt" a.csv map.txt >/dev/null
    perms=$(ls -l map.txt | cut -c1-10)
    [ "$perms" = "-rw-------" ]
    python3 -c "
import json
d = json.load(open('map.txt'))
assert d['version'] == 2
assert d['maps']['user']['alice'] == 'user_0001'
"
}

@test "anonymize: refuses an old text-format mapping file and leaves it alone" {
    cp "$ANON_FIXTURES/legacy_map_v1.txt" old_map.txt
    before=$(shasum old_map.txt)
    run anon "$ANON_FIXTURES/order_a.txt" a.csv old_map.txt
    [ "$status" -ne 0 ]
    [[ "$output" == *"not in the JSON mapping format"* ]]
    [ "$(shasum old_map.txt)" = "$before" ]
}

@test "anonymize: empty existing mapping file is treated as new" {
    : > map.txt
    run anon "$ANON_FIXTURES/order_a.txt" a.csv map.txt
    [ "$status" -eq 0 ]
    grep -q '"version": 2' map.txt
}

# ---------------------------------------------------------------------------
# Data check and arguments
# ---------------------------------------------------------------------------

@test "anonymize: data-check warning stops a non-interactive run without --yes" {
    printf 'user,job_id\nalice smith,1\n' > in.csv
    run anon in.csv out.csv map.txt < /dev/null
    [ "$status" -ne 0 ]
    [ ! -f out.csv ]
}

@test "anonymize: --yes continues past data-check warnings" {
    printf 'user,job_id\nalice smith,1\n' > in.csv
    run anon --yes in.csv out.csv map.txt < /dev/null
    [ "$status" -eq 0 ]
    ! grep -qF alice out.csv
}

@test "anonymize: rejects path traversal in the mapping path" {
    run anon "$ANON_FIXTURES/order_a.txt" out.csv ../../map.txt
    [ "$status" -ne 0 ]
}

@test "anonymize: fails when no identifying columns exist" {
    printf 'job_id,cpus_req\n1,4\n' > in.csv
    run anon in.csv out.csv map.txt
    [ "$status" -ne 0 ]
}
