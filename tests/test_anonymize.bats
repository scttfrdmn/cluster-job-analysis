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

# ---------------------------------------------------------------------------
# #36: --project-pattern
# ---------------------------------------------------------------------------
# projects.txt: proj8812345_general and proj8812345_cds share a project,
# proj8867890_main has its own, staff_ops has none and one row has no account.

PROJECT_PATTERN='proj([0-9]+)'

# Read one CSV column into the array "col", keeping blank cells (bats'
# $lines drops them).
read_column() {
    local value
    col=()
    while IFS= read -r value; do
        col+=("${value}")
    done < <(csv_column "$1" "$2")
}

@test "project: accounts from one project share an ID, other projects don't" {
    run anon --project-pattern "$PROJECT_PATTERN" "$ANON_FIXTURES/projects.txt" out.csv map.txt
    [ "$status" -eq 0 ]
    [ "$(head -1 out.csv | tr -d '\r')" = "user,group,account,partition,job_id,job_name,cpus_req,submit_time,status,project" ]
    read_column out.csv project
    [ "${#col[@]}" -eq 6 ]
    [[ "${col[0]}" =~ ^project_[0-9]{4}$ ]]
    [ "${col[1]}" = "${col[0]}" ]   # proj8812345_cds
    [ "${col[4]}" = "${col[0]}" ]   # proj8812345_general again
    [[ "${col[2]}" =~ ^project_[0-9]{4}$ ]]
    [ "${col[2]}" != "${col[0]}" ]  # proj8867890_main
    # The two accounts of one project still get different account IDs.
    read_column out.csv account
    [ "${col[0]}" != "${col[1]}" ]
}

@test "project: --project-pattern=REGEX form works" {
    run anon "--project-pattern=$PROJECT_PATTERN" "$ANON_FIXTURES/projects.txt" out.csv map.txt
    [ "$status" -eq 0 ]
    [ "$(csv_column out.csv project | sort -u | grep -c '^project_')" -eq 2 ]
}

@test "project: IDs are kept on a second run and new projects are added" {
    anon --project-pattern "$PROJECT_PATTERN" "$ANON_FIXTURES/projects.txt" jan.csv map.txt >/dev/null
    run anon --project-pattern "$PROJECT_PATTERN" "$ANON_FIXTURES/projects_more.txt" feb.csv map.txt
    [ "$status" -eq 0 ]
    jan_cds=$(csv_column jan.csv project | sed -n 2p)
    jan_main=$(csv_column jan.csv project | sed -n 3p)
    run csv_column feb.csv project
    [ "${lines[0]}" = "${jan_cds}" ]
    [ "${lines[2]}" = "${jan_main}" ]
    [ "${lines[1]}" = "project_0003" ]  # proj8899001: new, after the two existing
    python3 -c 'import json,sys; assert len(json.load(open(sys.argv[1]))["maps"]["project"]) == 3' map.txt
}

@test "project: an account that doesn't match gets a blank project and is counted" {
    run anon --project-pattern "$PROJECT_PATTERN" "$ANON_FIXTURES/projects.txt" out.csv map.txt
    [ "$status" -eq 0 ]
    [[ "$output" == *"1 of 4 accounts did not match --project-pattern"* ]]
    [[ "$output" == *"Projects: 2 in this file, from 3 of 4 accounts"* ]]
    read_column out.csv project
    [ "${#col[@]}" -eq 6 ]
    [ -z "${col[3]}" ]   # staff_ops
    [ -z "${col[5]}" ]   # no account
}

@test "project: new project IDs are numbered in random order" {
    printf 'user,account\n' > in.csv
    for n in 1 2 3 4 5 6 7 8; do printf 'u%s,proj100000%s_a\n' "$n" "$n" >> in.csv; done
    sorted_runs=0
    for attempt in 1 2; do
        rm -f out.csv map.txt
        anon --project-pattern "$PROJECT_PATTERN" in.csv out.csv map.txt >/dev/null
        # 1 when the IDs follow the order of the real project numbers. With 8
        # projects that happens by chance once in 40,320 runs.
        result=$(python3 -c '
import json, sys
m = json.load(open(sys.argv[1]))["maps"]["project"]
ids = [m[k] for k in sorted(m)]
assert sorted(ids) == ["project_%04d" % i for i in range(1, 9)], ids
print(1 if ids == sorted(ids) else 0)' map.txt)
        sorted_runs=$((sorted_runs + result))
    done
    [ "${sorted_runs}" -lt 2 ]
}

@test "project: real names, numbers and the pattern stay out of output, stdout, stderr and log" {
    anon --project-pattern "$PROJECT_PATTERN" "$ANON_FIXTURES/projects.txt" out.csv map.txt \
        > stdout.txt 2> stderr.txt
    anon --project-pattern "$PROJECT_PATTERN" "$ANON_FIXTURES/projects_more.txt" out2.csv map.txt \
        >> stdout.txt 2>> stderr.txt
    [ -s "$SECURITY_LOG" ]
    for f in out.csv out2.csv stdout.txt stderr.txt "$SECURITY_LOG"; do
        for s in proj8812345_general proj8812345_cds proj8867890_main proj8899001_sim \
                 staff_ops 8812345 8867890 8899001 _general _cds _main _sim \
                 "$PROJECT_PATTERN" '[0-9]+'; do
            if grep -qF -- "$s" "$f"; then
                echo "found '$s' in $f" >&2
                return 1
            fi
        done
    done
    # Only the mapping file holds them.
    grep -qF '"8812345"' map.txt
}

@test "project: without the option the output is unchanged" {
    # projects_expected_plain.txt and map_v1_3_0.txt were made from
    # projects.txt by the anonymizer before --project-pattern existed.
    ANON_PROJECT_PATTERN="$PROJECT_PATTERN" anon "$ANON_FIXTURES/projects.txt" out.csv map.txt >/dev/null
    cmp out.csv "$ANON_FIXTURES/projects_expected_plain.txt"
    python3 - map.txt "$ANON_FIXTURES/map_v1_3_0.txt" << 'PYEOF'
import json, sys
new, old = (json.load(open(p)) for p in sys.argv[1:])
assert new["maps"] == old["maps"], new["maps"]
assert "project" not in new["maps"]
PYEOF
}

@test "project: without the option an existing project column passes through" {
    printf 'user,account,project\nalice,proj8812345_general,chem\n' > in.csv
    run anon in.csv out.csv map.txt
    [ "$status" -eq 0 ]
    [[ "$output" == *"not reviewed"* ]]
    [ "$(csv_column out.csv project)" = "chem" ]
}

@test "project: short rows get the project in its own column" {
    printf 'user,account,job_id\nalice,proj8812345_general\n' > in.csv
    run anon --project-pattern "$PROJECT_PATTERN" in.csv out.csv map.txt
    [ "$status" -eq 0 ]
    [ "$(sed -n 2p out.csv | tr -d '\r')" = "user_0001,account_0001,,project_0001" ]
}

@test "project: each error exits non-zero and writes nothing" {
    local pattern
    printf 'user,job_id\nalice,1\n' > no_account.csv
    printf 'user,account,project\nalice,proj8812345_general,x\n' > has_project.csv
    check_error() {
        # $1 = expected message, $2 = input file, $3... = options
        local expected="$1" input="$2"
        shift 2
        rm -f out.csv map.txt
        run anon "$@" "$input" out.csv map.txt
        echo "$* -> $status: $output"
        [ "$status" -ne 0 ]
        [[ "$output" == *"$expected"* ]]
        [ ! -e out.csv ]
        [ ! -e map.txt ]
    }
    input="$ANON_FIXTURES/projects.txt"
    for pattern in 'proj([0-9]+' 'proj(?<x)'; do
        check_error "is not a valid regular expression" "$input" --project-pattern "$pattern"
        [[ "$output" != *"$pattern"* ]]
    done
    for pattern in 'proj[0-9]+' '(proj)([0-9]+)' ''; do
        check_error "needs exactly one capture group" "$input" --project-pattern "$pattern"
    done
    check_error "needs an 'account' column" no_account.csv --project-pattern "$PROJECT_PATTERN"
    check_error "already has a 'project' column" has_project.csv --project-pattern "$PROJECT_PATTERN"
    # The option as the last argument, with no value after it.
    rm -f out.csv map.txt
    run anon "$input" out.csv map.txt --project-pattern
    [ "$status" -ne 0 ]
    [[ "$output" == *"needs a regular expression"* ]]
    [ ! -e out.csv ]
    [ ! -e map.txt ]
}

@test "project: a v1.3.0 mapping file loads and keeps its IDs" {
    cp "$ANON_FIXTURES/map_v1_3_0.txt" map.txt
    run anon --project-pattern "$PROJECT_PATTERN" "$ANON_FIXTURES/projects_more.txt" out.csv map.txt
    [ "$status" -eq 0 ]
    python3 - map.txt "$ANON_FIXTURES/map_v1_3_0.txt" << 'PYEOF'
import json, sys
new, old = (json.load(open(p)) for p in sys.argv[1:])
assert new["hmac_key"] == old["hmac_key"]
for category, names in old["maps"].items():
    for name, anon_id in names.items():
        assert new["maps"][category][name] == anon_id, (category, anon_id)
assert new["maps"]["account"]["proj8899001_sim"] == "account_0005"
assert sorted(new["maps"]["project"].values()) == ["project_0001", "project_0002", "project_0003"]
PYEOF
    # bob's account was account_0001 in the v1.3.0 mapping.
    [ "$(csv_column out.csv account | head -1)" = "account_0001" ]
}

@test "project: with the option, new account and group IDs are numbered in random order" {
    printf 'user,group,account\n' > in.csv
    for n in 1 2 3 4 5 6 7 8; do printf 'u%s,proj100000%s,proj100000%s_a\n' "$n" "$n" "$n" >> in.csv; done
    sorted_in=""
    for attempt in 1 2; do
        rm -f out.csv map.txt
        anon --project-pattern "$PROJECT_PATTERN" in.csv out.csv map.txt >/dev/null
        # Name the categories whose IDs follow the sorted order of the real
        # names. With 8 names, that happens by chance once in 40,320 runs.
        sorted_in+=$(python3 -c '
import json, sys
maps = json.load(open(sys.argv[1]))["maps"]
for category in ("account", "group", "user"):
    ids = [maps[category][k] for k in sorted(maps[category])]
    assert sorted(ids) == ["%s_%04d" % (category, i) for i in range(1, 9)], ids
    if ids == sorted(ids):
        print(category)' map.txt)$'\n'
    done
    # No category is in sorted order on both runs.
    echo "sorted: ${sorted_in}"
    [ -z "$(printf '%s' "${sorted_in}" | grep -v '^$' | sort | uniq -d)" ]
    # Without the option, the same file is numbered in sorted order.
    rm -f out.csv map.txt
    anon in.csv out.csv map.txt >/dev/null
    [ "$(csv_column out.csv account | head -1)" = "account_0001" ]
    [ "$(csv_column out.csv account | tail -1)" = "account_0008" ]
}
