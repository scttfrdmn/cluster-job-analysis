#!/usr/bin/env bats
# Options every job exporter takes through lib/common.sh: --format (#9) and
# --incremental, --state-file and --reset (#10).

load helpers.bash

setup() {
    TEST_DIR=$(mktemp -d)
    cd "$TEST_DIR"
    export SECURITY_LOG="$TEST_DIR/security.log"
    MOCK_BIN="$TEST_DIR/mock_bin"
    mkdir -p "$MOCK_BIN"
    umask 022
}

teardown() {
    cd /
    rm -rf "$TEST_DIR"
}

mock_cmd() {
    if [[ -n "${2:-}" ]]; then
        printf '#!/bin/bash\ncat "%s"\n' "$2" > "$MOCK_BIN/$1"
    else
        printf '#!/bin/bash\nexit 0\n' > "$MOCK_BIN/$1"
    fi
    chmod +x "$MOCK_BIN/$1"
}

mock_all() {
    mock_cmd sacct "$FIXTURES/slurm/sacct_parsable2.txt"
    install_mock_bhist "$MOCK_BIN"
    install_mock_qacct "$MOCK_BIN"
    # condor_history records its constraint (-constraint is the first argument)
    cat > "$MOCK_BIN/condor_history" <<MOCK
#!/bin/bash
printf '%s\n' "\$2" > "$TEST_DIR/constraint.txt"
cat "$FIXTURES/htcondor/condor_history.txt"
MOCK
    chmod +x "$MOCK_BIN/condor_history"
    mock_cmd qstat
}

run_export() {
    local script="$1"
    shift
    run env PATH="$MOCK_BIN:$PATH" PBS_ACCT_DIR="$FIXTURES/pbs" \
        bash "$REPO_ROOT/$script" "$@"
}

file_mode() {
    stat -c '%a' "$1" 2>/dev/null || stat -f '%Lp' "$1"
}

exporter_args() {
    case "$1" in
        export_with_users.sh)        echo "2024-01-15 2024-01-15" ;;
        export_lsf_comprehensive.sh) echo "2024/01/15 2024/01/15" ;;
        export_lsf_data.sh)          echo "2024/01/15 2024/01/15" ;;
        export_pbs_comprehensive.sh) echo "20240115 20240115" ;;
        export_pbs_data.sh)          echo "20240115 20240115" ;;
        export_uge_comprehensive.sh) echo "01/15/2024 01/15/2024" ;;
        export_uge_data.sh)          echo "01/15/2024 01/15/2024" ;;
        export_htcondor_data.sh)     echo "30" ;;
    esac
}

JOB_EXPORTERS="export_with_users.sh export_lsf_comprehensive.sh export_lsf_data.sh
export_pbs_comprehensive.sh export_pbs_data.sh export_uge_comprehensive.sh
export_uge_data.sh export_htcondor_data.sh"

yesterday() {
    date -d yesterday "+$1" 2>/dev/null || date -v-1d "+$1"
}

year_ago() {
    date -d '1 year ago' "+$1" 2>/dev/null || date -v-1y "+$1"
}

# write_state <file> <scheduler> <covered_until> [extra JSON members]
write_state() {
    printf '{"format": "sjexport-state", "version": 1, "scheduler": "%s", "covered_until": "%s"%s}\n' \
        "$2" "$3" "${4:+, $4}" > "$1"
}

# json_get <file> <key>: a top-level member of a JSON object
json_get() {
    python3 -I -c 'import json, sys; print(json.load(open(sys.argv[1]))[sys.argv[2]])' "$1" "$2"
}

# ---------------------------------------------------------------------------
# Option errors
# ---------------------------------------------------------------------------

@test "every job exporter rejects and logs an unknown option" {
    mock_all
    for script in $JOB_EXPORTERS; do
        rm -f "$SECURITY_LOG"
        run_export "$script" --frobnicate
        [ "$status" -ne 0 ] || { echo "$script accepted it"; return 1; }
        [[ "$output" == *"Unknown option: --frobnicate"* ]]
        grep -q 'Validation failed: type=option' "$SECURITY_LOG"
    done
    [ -z "$(ls ./*.csv 2>/dev/null)" ]
}

@test "an unknown --format is rejected and logged" {
    mock_all
    for bad in xml 'csv;id' JSON ''; do
        run_export export_uge_data.sh --format "$bad" 01/15/2024 01/15/2024
        [ "$status" -ne 0 ] || { echo "accepted: $bad"; return 1; }
    done
    grep -q 'Validation failed: type=format' "$SECURITY_LOG"
    [ -z "$(ls ./*_jobs_* 2>/dev/null)" ]
}

@test "--format and --state-file need a value" {
    mock_all
    run_export export_uge_data.sh --format
    [ "$status" -ne 0 ]
    [[ "$output" == *"--format needs a value"* ]]
    run_export export_uge_data.sh --incremental --state-file
    [ "$status" -ne 0 ]
    [[ "$output" == *"--state-file needs a value"* ]]
}

@test "--reset without --incremental is an error" {
    mock_all
    run_export export_with_users.sh --reset
    [ "$status" -ne 0 ]
    [[ "$output" == *"--reset only goes with --incremental"* ]]
}

@test "a state file path with traversal or shell characters is rejected" {
    mock_all
    for bad in '../state.json' 'a/../../state.json' 'state;id.json' 'st ate.json' '$(id).json'; do
        rm -f "$SECURITY_LOG"
        run_export export_with_users.sh --incremental --state-file "$bad"
        [ "$status" -ne 0 ] || { echo "accepted: $bad"; return 1; }
        grep -q 'Validation failed: type=state_file' "$SECURITY_LOG"
    done
    [ -z "$(ls ./*_jobs_* 2>/dev/null)" ]
}

@test "after -- every argument is a date, even one that looks like an option" {
    mock_all
    run_export export_with_users.sh -- --format
    [ "$status" -ne 0 ]
    [[ "$output" == *"Invalid start date"* ]]
}

# ---------------------------------------------------------------------------
# --format
# ---------------------------------------------------------------------------

@test "every job exporter writes JSON Lines with --format jsonl" {
    mock_all
    for script in $JOB_EXPORTERS; do
        rm -f ./*_jobs_*
        # shellcheck disable=SC2046
        run_export "$script" --format jsonl $(exporter_args "$script")
        [ "$status" -eq 0 ] || { echo "$script: $output"; return 1; }
        out=$(ls ./*_jobs_with_users_*.jsonl)
        [ -z "$(ls ./*.csv 2>/dev/null)" ] || { echo "$script left its CSV"; return 1; }
        [ "$(file_mode "$out")" = 600 ] || { echo "$script: $out is $(file_mode "$out")"; return 1; }
        [ -f "$out.sha256" ] && [ "$(file_mode "$out.sha256")" = 600 ]
        records=$(wc -l < "$out" | tr -d ' ')
        [ "$records" -gt 0 ]
        python3 -I -c 'import json, sys; [json.loads(l) for l in open(sys.argv[1])]' "$out"
        [[ "$output" == *"Export complete: ${records} records in ${out#./}"* ]]
        [[ "$output" == *"anonymize_cluster_data.sh ${out#./} "*"_jobs_anonymized.jsonl"* ]]
        grep -qE "Export completed: .* records=${records} .*\.jsonl" "$SECURITY_LOG"
    done
}

@test "--format json writes one JSON array, with null for blank cells" {
    mock_all
    run_export export_with_users.sh 2024-01-15 2024-01-15 --format=json
    [ "$status" -eq 0 ]
    out=$(ls ./slurm_jobs_with_users_*.json)
    run_export export_with_users.sh 2024-01-15 2024-01-15
    csv=$(ls ./slurm_jobs_with_users_*.csv)
    python3 -I - "$out" "$csv" <<'PY'
import csv, json, sys
records = json.load(open(sys.argv[1]))
rows = list(csv.DictReader(open(sys.argv[2], newline='')))
assert len(records) == len(rows) > 0, (len(records), len(rows))
for record, row in zip(records, rows):
    assert list(record) == list(row)
    assert record == {k: (v if v != '' else None) for k, v in row.items()}, record
assert any(v is None for r in records for v in r.values())
PY
    if command -v sha256sum >/dev/null; then sha256sum -c "$out.sha256"; else shasum -a 256 -c "$out.sha256"; fi
}

@test "--format csv is the default output" {
    mock_all
    run_export export_uge_data.sh --format csv 01/15/2024 01/15/2024
    [ "$status" -eq 0 ]
    ls ./uge_jobs_with_users_*.csv
    [ -z "$(ls ./*.json* 2>/dev/null)" ]
}

# ---------------------------------------------------------------------------
# --incremental
# ---------------------------------------------------------------------------

@test "incremental: the first run covers one year ago through yesterday and saves its place" {
    mock_all
    run_export export_uge_data.sh --incremental
    [ "$status" -eq 0 ]
    [[ "$output" == *"Date range: $(year_ago %m/%d/%Y) to $(yesterday %m/%d/%Y)"* ]]
    state=export_uge_data_state.json
    [ "$(file_mode "$state")" = 600 ]
    [ "$(json_get "$state" covered_until)" = "$(yesterday %Y-%m-%d)T23:59:59" ]
    [ "$(json_get "$state" scheduler)" = uge ]
    [ "$(json_get "$state" last_output)" = "$(ls uge_jobs_with_users_*.csv)" ]
    [[ "$output" == *"next export starts after $(yesterday %Y-%m-%d)T23:59:59"* ]]
}

@test "incremental: a second run the same day is up to date and writes nothing" {
    mock_all
    run_export export_with_users.sh --incremental
    [ "$status" -eq 0 ]
    rm -f ./*.csv ./*.sha256
    before=$(cat export_with_users_state.json)
    run_export export_with_users.sh --incremental
    [ "$status" -eq 0 ]
    [[ "$output" == *"Up to date: export_with_users_state.json"* ]]
    [ -z "$(ls ./*.csv 2>/dev/null)" ]
    [ "$(cat export_with_users_state.json)" = "$before" ]
}

@test "incremental: the next run starts the day after the state's last day" {
    mock_all
    write_state export_pbs_data_state.json pbs 2024-01-14T23:59:59
    run_export export_pbs_data.sh --incremental
    [ "$status" -eq 0 ]
    [[ "$output" == *"20240115 to $(yesterday %Y%m%d)"* ]]
    [ "$(json_get export_pbs_data_state.json covered_until)" = "$(yesterday %Y-%m-%d)T23:59:59" ]
}

@test "incremental: each scheduler's date format comes from the state" {
    mock_all
    write_state export_lsf_data_state.json lsf 2024-01-14T23:59:59
    run_export export_lsf_data.sh --incremental
    [ "$status" -eq 0 ]
    grep -q -- '-C 2024/01/15,' "$MOCK_BIN/bhist.args"
    write_state export_uge_comprehensive_state.json uge 2024-02-28T23:59:59
    run_export export_uge_comprehensive.sh --incremental
    [ "$status" -eq 0 ]
    [[ "$output" == *"02/29/2024 to $(yesterday %m/%d/%Y)"* ]]
    grep -q -- '-b 202401290000' "$MOCK_BIN/qacct.args"   # 31 days of lookback
}

@test "incremental: dates on the command line win, and the state records the end" {
    mock_all
    write_state export_uge_data_state.json uge 2023-06-30T23:59:59
    run_export export_uge_data.sh --incremental 01/15/2024 01/15/2024
    [ "$status" -eq 0 ]
    [[ "$output" == *"Date range: 01/15/2024 to 01/15/2024"* ]]
    [ "$(json_get export_uge_data_state.json covered_until)" = 2024-01-15T23:59:59 ]
    [ "$(json_get export_uge_data_state.json records)" -gt 0 ]
}

@test "incremental: --state-file chooses the file, and each exporter has its own by default" {
    mock_all
    run_export export_lsf_data.sh --incremental --state-file=lsf.state 2024/01/15 2024/01/15
    [ "$status" -eq 0 ]
    [ -f lsf.state ] && [ ! -f export_lsf_data_state.json ]
    run_export export_lsf_comprehensive.sh --incremental 2024/01/15 2024/01/15
    [ "$status" -eq 0 ]
    [ -f export_lsf_comprehensive_state.json ]
}

@test "incremental: a corrupt state file stops the export and says how to recover" {
    mock_all
    echo 'not json' > export_with_users_state.json
    run_export export_with_users.sh --incremental
    [ "$status" -ne 0 ]
    [[ "$output" == *"--reset"* ]]
    [ -z "$(ls ./*.csv 2>/dev/null)" ]
    [ "$(cat export_with_users_state.json)" = 'not json' ]
}

@test "incremental: another scheduler's state file is refused" {
    mock_all
    write_state shared.json slurm 2024-01-14T23:59:59
    run_export export_uge_data.sh --incremental --state-file shared.json
    [ "$status" -ne 0 ]
    [[ "$output" == *"slurm export, not uge"* ]]
    [ -z "$(ls ./*.csv 2>/dev/null)" ]
}

@test "incremental: --reset ignores the state and starts over" {
    mock_all
    echo 'not json' > export_with_users_state.json
    run_export export_with_users.sh --incremental --reset
    [ "$status" -eq 0 ]
    [[ "$output" == *"Date range: $(year_ago %Y-%m-%d) to $(yesterday %Y-%m-%d)"* ]]
    [ "$(json_get export_with_users_state.json covered_until)" = "$(yesterday %Y-%m-%d)T23:59:59" ]
}

@test "incremental: the state names the converted file with --format" {
    mock_all
    run_export export_with_users.sh --incremental --format jsonl 2024-01-15 2024-01-15
    [ "$status" -eq 0 ]
    [ "$(json_get export_with_users_state.json last_output)" = "$(ls slurm_jobs_with_users_*.jsonl)" ]
}

@test "without --incremental no state file is read or written" {
    mock_all
    echo 'not json' > export_uge_data_state.json
    run_export export_uge_data.sh 01/15/2024 01/15/2024
    [ "$status" -eq 0 ]
    [ "$(cat export_uge_data_state.json)" = 'not json' ]
    [ "$(ls ./*state* | wc -l | tr -d ' ')" = 1 ]
}

@test "HTCondor incremental: the window starts where the last one ended" {
    mock_all
    write_state export_htcondor_data_state.json htcondor 2024-01-31T23:59:59 '"covered_until_epoch": 1706745599'
    run_export export_htcondor_data.sh --incremental
    [ "$status" -eq 0 ]
    read -r _ _ since _ _ _ until < "$TEST_DIR/constraint.txt"
    [ "$since" = 1706745599 ]
    [ "$(json_get export_htcondor_data_state.json covered_until_epoch)" = "$until" ]
    # The next run picks up from there
    run_export export_htcondor_data.sh --incremental
    [ "$status" -eq 0 ]
    read -r _ _ since2 _ < "$TEST_DIR/constraint.txt"
    [ "$since2" = "$until" ]
}

@test "HTCondor incremental: the first run, or --reset, goes back DAYS" {
    mock_all
    run_export export_htcondor_data.sh --incremental 7
    [ "$status" -eq 0 ]
    read -r _ _ since _ _ _ until < "$TEST_DIR/constraint.txt"
    [ $((until - since)) -eq $((7 * 86400)) ]
    run_export export_htcondor_data.sh 7 --incremental --reset
    [ "$status" -eq 0 ]
    read -r _ _ since _ _ _ until < "$TEST_DIR/constraint.txt"
    [ $((until - since)) -eq $((7 * 86400)) ]
}

# ---------------------------------------------------------------------------
# Anonymizing JSON and JSON Lines
# ---------------------------------------------------------------------------

@test "the anonymizer reads and writes JSON Lines" {
    mock_all
    run_export export_with_users.sh --format jsonl 2024-01-15 2024-01-15
    [ "$status" -eq 0 ]
    in=$(ls slurm_jobs_with_users_*.jsonl)
    records=$(wc -l < "$in" | tr -d ' ')
    grep -q '"user": "alice"' "$in"
    run bash "$REPO_ROOT/anonymize_cluster_data.sh" --yes "$in" anon.jsonl map.json
    [ "$status" -eq 0 ] || { echo "$output"; return 1; }
    [ "$(wc -l < anon.jsonl | tr -d ' ')" = "$records" ]
    run grep -c 'alice' anon.jsonl
    [ "$output" = 0 ]
    grep -q '"user": "user_0001"' anon.jsonl
    grep -q "records=${records}" "$SECURITY_LOG"
}

@test "the anonymizer converts between formats by the output's extension" {
    mock_all
    run_export export_with_users.sh --format json 2024-01-15 2024-01-15
    in=$(ls slurm_jobs_with_users_*.json)
    run bash "$REPO_ROOT/anonymize_cluster_data.sh" --yes "$in" anon.csv map.json
    [ "$status" -eq 0 ] || { echo "$output"; return 1; }
    run_export export_with_users.sh 2024-01-15 2024-01-15
    run bash "$REPO_ROOT/anonymize_cluster_data.sh" --yes "$(ls slurm_jobs_with_users_*.csv)" anon2.csv map.json
    [ "$status" -eq 0 ]
    # Same mapping, same data: identical output whichever format it came from
    diff anon.csv anon2.csv
    run bash "$REPO_ROOT/anonymize_cluster_data.sh" --yes anon.csv anon.json map2.json
    [ "$status" -eq 0 ]
    python3 -I -c 'import json, sys; assert isinstance(json.load(open(sys.argv[1])), list)' anon.json
}

@test "the anonymizer reports a malformed JSON file without a traceback" {
    printf '{"user": "alice"}\nnot json\n' > bad.jsonl
    run bash "$REPO_ROOT/anonymize_cluster_data.sh" --yes bad.jsonl out.jsonl map.json
    [ "$status" -ne 0 ]
    [[ "$output" == *"line 2 is not JSON"* ]]
    [[ "$output" != *"Traceback"* ]]
}

# ---------------------------------------------------------------------------
# Selecting each job once (#10, #67)
# ---------------------------------------------------------------------------

# A sacct that records its arguments, one per line
mock_sacct_args() {
    cat > "$MOCK_BIN/sacct" <<MOCK
#!/bin/bash
printf '%s\n' "\$@" > "$TEST_DIR/sacct.args"
cat "$FIXTURES/slurm/sacct_parsable2.txt"
MOCK
    chmod +x "$MOCK_BIN/sacct"
}

@test "SLURM: the end date covers the whole day (#67)" {
    mock_all
    mock_sacct_args
    run_export export_with_users.sh 2024-01-01 2024-01-15
    [ "$status" -eq 0 ]
    grep -qx -- '2024-01-01' "$TEST_DIR/sacct.args"
    grep -qx -- '2024-01-15T23:59:59' "$TEST_DIR/sacct.args"
    # Without --incremental, jobs in every state are exported, as before
    run grep -c -- '--state' "$TEST_DIR/sacct.args"
    [ "$output" = 0 ]
}

@test "SLURM incremental: sacct is asked only for jobs that ended" {
    mock_all
    mock_sacct_args
    run_export export_with_users.sh --incremental
    [ "$status" -eq 0 ]
    grep -qx -- '--state=BF,CA,CD,DL,F,NF,OOM,PR,TO' "$TEST_DIR/sacct.args"
    grep -qx -- "$(yesterday %Y-%m-%d)T23:59:59" "$TEST_DIR/sacct.args"
}

@test "UGE incremental: qacct looks back 31 days and only jobs that ended in the range are kept" {
    mock_all
    # The fixture's jobs all ended on 01/15/2024
    run_export export_uge_data.sh --incremental 01/15/2024 01/15/2024
    [ "$status" -eq 0 ]
    grep -q -- '-b 202312150000 -e 202401152359.59' "$MOCK_BIN/qacct.args"
    [[ "$output" == *"kept 3 jobs that ended in the range; 0 ended before it"* ]]
    [ "$(json_get export_uge_data_state.json records)" = 3 ]
    # The next day: the same jobs come back from qacct (they started in the
    # lookback) but were exported already
    rm -f ./*.csv ./*.sha256
    run_export export_uge_comprehensive.sh --incremental --state-file export_uge_data_state.json 01/16/2024 01/16/2024
    [ "$status" -eq 0 ]
    [[ "$output" == *"kept 0 jobs that ended in the range; 3 ended before it"* ]]
    [ "$(wc -l < "$(ls uge_jobs_with_users_*.csv)" | tr -d ' ')" = 1 ]
}

@test "UGE incremental: SJE_LOOKBACK_DAYS sets the lookback and is validated" {
    mock_all
    run env SJE_LOOKBACK_DAYS=5 PATH="$MOCK_BIN:$PATH" bash "$REPO_ROOT/export_uge_data.sh" --incremental 01/15/2024 01/15/2024
    [ "$status" -eq 0 ]
    grep -q -- '-b 202401100000 ' "$MOCK_BIN/qacct.args"
    for bad in '5; id' 0 -1 x; do
        run env SJE_LOOKBACK_DAYS="$bad" PATH="$MOCK_BIN:$PATH" bash "$REPO_ROOT/export_uge_data.sh" --incremental 01/15/2024 01/15/2024
        [ "$status" -ne 0 ] || { echo "accepted: $bad"; return 1; }
    done
    grep -q 'Validation failed: type=lookback_days' "$SECURITY_LOG"
}

@test "UGE without --incremental keeps its start-time selection" {
    mock_all
    run env SJE_LOOKBACK_DAYS=x PATH="$MOCK_BIN:$PATH" bash "$REPO_ROOT/export_uge_data.sh" 01/16/2024 01/16/2024
    [ "$status" -eq 0 ]
    grep -q -- '-b 202401160000 ' "$MOCK_BIN/qacct.args"
    [ "$(wc -l < "$(ls uge_jobs_with_users_*.csv)" | tr -d ' ')" = 4 ]
}
