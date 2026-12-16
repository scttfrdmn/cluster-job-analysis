#!/usr/bin/env bats
# The behavior every job exporter shares through lib/common.sh: date handling,
# private output files, checksums, audit logging and the closing instructions.

load helpers.bash

setup() {
    TEST_DIR=$(mktemp -d)
    cd "$TEST_DIR"
    export SECURITY_LOG="$TEST_DIR/security.log"
    MOCK_BIN="$TEST_DIR/mock_bin"
    mkdir -p "$MOCK_BIN"
    # Start from a permissive umask, so the test shows the scripts tighten it
    umask 022
}

teardown() {
    cd /
    rm -rf "$TEST_DIR"
}

# mock_cmd <name> [fixture]: a scheduler command that prints the fixture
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
    mock_cmd condor_history "$FIXTURES/htcondor/condor_history.txt"
    mock_cmd qstat
}

# run_export <script> [args...]: run an exporter against the mocks
run_export() {
    local script="$1"
    shift
    run env PATH="$MOCK_BIN:$PATH" PBS_ACCT_DIR="$FIXTURES/pbs" \
        bash "$REPO_ROOT/$script" "$@"
}

file_mode() {
    stat -c '%a' "$1" 2>/dev/null || stat -f '%Lp' "$1"
}

# Each job exporter, with arguments covering a day of the fixtures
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

# ---------------------------------------------------------------------------
# Private output, checksum and audit log (#49)
# ---------------------------------------------------------------------------

@test "every job exporter writes its CSV and checksum owner-only (600)" {
    mock_all
    for script in $JOB_EXPORTERS; do
        rm -f ./*.csv ./*.sha256
        # shellcheck disable=SC2046
        run_export "$script" $(exporter_args "$script")
        if [ "$status" -ne 0 ]; then
            echo "$script failed: $output"
            return 1
        fi
        csv=$(ls ./*_jobs_with_users_*.csv)
        [ "$(file_mode "$csv")" = 600 ] || { echo "$script: $csv is $(file_mode "$csv")"; return 1; }
        [ -f "$csv.sha256" ] || { echo "$script: no checksum"; return 1; }
        [ "$(file_mode "$csv.sha256")" = 600 ]
    done
}

@test "every job exporter logs the start and the record count" {
    mock_all
    for script in $JOB_EXPORTERS; do
        rm -f "$SECURITY_LOG" ./*.csv ./*.sha256
        # shellcheck disable=SC2046
        run_export "$script" $(exporter_args "$script")
        [ "$status" -eq 0 ]
        grep -q 'Export started' "$SECURITY_LOG" || { echo "$script: no start"; return 1; }
        grep -qE 'Export completed: .* records=[1-9]' "$SECURITY_LOG" || { echo "$script: no completion"; return 1; }
    done
}

@test "the checksum file verifies the export" {
    mock_all
    run_export export_uge_data.sh 01/15/2024 01/15/2024
    [ "$status" -eq 0 ]
    csv=$(ls ./uge_jobs_with_users_*.csv)
    if command -v sha256sum >/dev/null; then
        sha256sum -c "$csv.sha256"
    else
        shasum -a 256 -c "$csv.sha256"
    fi
}

@test "the summary line counts the exported jobs" {
    mock_all
    run_export export_uge_data.sh 01/15/2024 01/15/2024
    [ "$status" -eq 0 ]
    csv=$(ls ./uge_jobs_with_users_*.csv)
    rows=$(( $(wc -l < "$csv") - 1 ))
    [[ "$output" == *"Export complete: ${rows} records in ${csv#./}"* ]]
}

# ---------------------------------------------------------------------------
# Dates
# ---------------------------------------------------------------------------

@test "every job exporter that takes dates rejects injection in them" {
    mock_all
    for script in $JOB_EXPORTERS; do
        [ "$script" = export_htcondor_data.sh ] && continue
        run_export "$script" '2024-01-01; touch pwned' 2024-12-31
        [ "$status" -ne 0 ] || { echo "$script accepted it"; return 1; }
        [ ! -e pwned ]
        grep -q 'Validation failed: type=date' "$SECURITY_LOG"
    done
}

@test "every job exporter rejects a range that ends before it starts" {
    mock_all
    for script in $JOB_EXPORTERS; do
        [ "$script" = export_htcondor_data.sh ] && continue
        # shellcheck disable=SC2046
        set -- $(exporter_args "$script")
        # The fixture day as the end, and the same day a year later as the start
        start=$(echo "$1" | sed 's/2024/2025/')
        run_export "$script" "$start" "$2"
        [ "$status" -ne 0 ] || { echo "$script accepted it"; return 1; }
        [[ "$output" == *"is after end date"* ]]
    done
}

@test "a one-day range (start equals end) is accepted" {
    mock_all
    run_export export_uge_data.sh 01/15/2024 01/15/2024
    [ "$status" -eq 0 ]
}

@test "with no dates the range is one year ago through today" {
    mock_all
    run_export export_uge_data.sh
    [ "$status" -eq 0 ]
    start=$(date -d '1 year ago' +%m/%d/%Y 2>/dev/null || date -v-1y +%m/%d/%Y)
    [[ "$output" == *"Date range: ${start} to $(date +%m/%d/%Y)"* ]]
}

@test "sje_date_key orders dates in every scheduler format" {
    source "$REPO_ROOT/lib/common.sh"
    [ "$(sje_date_key slurm 2024-03-07)" = 20240307 ]
    [ "$(sje_date_key lsf 2024/03/07)" = 20240307 ]
    [ "$(sje_date_key pbs 20240307)" = 20240307 ]
    [ "$(sje_date_key uge 03/07/2024)" = 20240307 ]
}

@test "sje_default_date matches each scheduler's format" {
    source "$REPO_ROOT/lib/common.sh"
    [[ "$(sje_default_date slurm today)" =~ ^[0-9]{4}-[0-9]{2}-[0-9]{2}$ ]]
    [[ "$(sje_default_date lsf year_ago)" =~ ^[0-9]{4}/[0-9]{2}/[0-9]{2}$ ]]
    [[ "$(sje_default_date pbs year_ago)" =~ ^[0-9]{8}$ ]]
    [[ "$(sje_default_date uge year_ago)" =~ ^[0-9]{2}/[0-9]{2}/[0-9]{4}$ ]]
}

# ---------------------------------------------------------------------------
# HTCondor days argument (#48)
# ---------------------------------------------------------------------------

@test "HTCondor exporter rejects a days argument that would edit the constraint" {
    mock_all
    for bad in '1)) || (true' '30; id' '-5' '0' '36501' '1e3' ''; do
        [ -z "$bad" ] && continue
        run_export export_htcondor_data.sh "$bad"
        [ "$status" -ne 0 ] || { echo "accepted: $bad"; return 1; }
    done
    grep -q 'Validation failed: type=days' "$SECURITY_LOG"
}

@test "HTCondor exporter passes a plain number of days into the constraint" {
    cat > "$MOCK_BIN/condor_history" <<MOCK
#!/bin/bash
printf '%s\n' "\$2" > "$TEST_DIR/constraint.txt"
cat "$FIXTURES/htcondor/condor_history.txt"
MOCK
    chmod +x "$MOCK_BIN/condor_history"
    run_export export_htcondor_data.sh 030
    [ "$status" -eq 0 ]
    read -r _ gt since _ _ le until < "$TEST_DIR/constraint.txt"
    [ "$gt" = '>' ] && [ "$le" = '<=' ]
    [[ "$since" =~ ^[0-9]+$ && "$until" =~ ^[0-9]+$ ]]
    [ $((until - since)) -eq $((30 * 86400)) ]
    grep -qx "CompletionDate > $since && CompletionDate <= $until" "$TEST_DIR/constraint.txt"
}

# ---------------------------------------------------------------------------
# PBS accounting files (#50)
# ---------------------------------------------------------------------------

@test "PBS exporter reads compressed accounting files" {
    mock_cmd qstat
    mkdir acct
    gzip -c "$FIXTURES/pbs/20240115" > acct/20240115.gz
    run env PATH="$MOCK_BIN:$PATH" PBS_ACCT_DIR="$TEST_DIR/acct" \
        bash "$REPO_ROOT/export_pbs_comprehensive.sh" 20240115 20240115
    [ "$status" -eq 0 ]
    [[ "$output" == *"Found 1 accounting files"* ]]
    csv=$(ls ./pbs_jobs_with_users_*.csv)
    [ "$(wc -l < "$csv")" -gt 1 ]
}

@test "PBS exporter reads a day once when it is both plain and compressed" {
    mock_cmd qstat
    mkdir acct
    cp "$FIXTURES/pbs/20240115" acct/20240115
    gzip -c "$FIXTURES/pbs/20240115" > acct/20240115.gz
    run env PATH="$MOCK_BIN:$PATH" PBS_ACCT_DIR="$TEST_DIR/acct" \
        bash "$REPO_ROOT/export_pbs_comprehensive.sh" 20240115 20240115
    [ "$status" -eq 0 ]
    [[ "$output" == *"Found 1 accounting files"* ]]
}

@test "PBS exporter skips accounting files outside the range" {
    mock_cmd qstat
    mkdir acct
    cp "$FIXTURES/pbs/20240115" acct/20240115
    cp "$FIXTURES/pbs/20240115" acct/20240201
    run env PATH="$MOCK_BIN:$PATH" PBS_ACCT_DIR="$TEST_DIR/acct" \
        bash "$REPO_ROOT/export_pbs_comprehensive.sh" 20240101 20240131
    [ "$status" -eq 0 ]
    [[ "$output" == *"Found 1 accounting files"* ]]
}

@test "PBS exporter runs without PBS_HOME set" {
    mock_cmd qstat
    run env -u PBS_HOME PATH="$MOCK_BIN:$PATH" PBS_ACCT_DIR="$FIXTURES/pbs" \
        bash "$REPO_ROOT/export_pbs_comprehensive.sh" 20240115 20240115
    [ "$status" -eq 0 ]
    [[ "$output" != *"unbound variable"* ]]
}

@test "PBS exporter checks the accounting files before parsing them" {
    script="$REPO_ROOT/export_pbs_comprehensive.sh"
    check=$(grep -n 'Validating accounting files' "$script" | cut -d: -f1)
    parse=$(grep -n '^sje_python pbs_jobs ' "$script" | cut -d: -f1)
    [ "$check" -lt "$parse" ]
}

# ---------------------------------------------------------------------------
# Closing instructions
# ---------------------------------------------------------------------------

@test "no script tells users to run a helper that doesn't exist" {
    cd "$REPO_ROOT"
    # Every ./name.sh or name.py an echo line tells users to run must be in
    # the repo. Paths into a site's install (/path/to/settings.sh) don't count.
    missing=""
    for ref in $(grep -hoE 'echo .*' ./*.sh lib/*.sh | grep -oE '(^|[[:space:]"])(\./)?[a-z_]+\.(sh|py)\b' | grep -oE '[a-z_]+\.(sh|py)' | sort -u); do
        [ -e "$ref" ] || [ -e "lib/$ref" ] || missing="$missing $ref"
    done
    [ -z "$missing" ] || { echo "missing:$missing"; return 1; }
}

@test "job exporters suggest a mapping name the anonymizer accepts" {
    mock_all
    run_export export_uge_data.sh 01/15/2024 01/15/2024
    [ "$status" -eq 0 ]
    [[ "$output" == *"./anonymize_cluster_data.sh uge_jobs_with_users_"*" uge_jobs_anonymized.csv uge_mapping.txt"* ]]
}

# ---------------------------------------------------------------------------
# UGE qacct query (#46)
# ---------------------------------------------------------------------------

@test "sje_qacct_time gives qacct's [[CC]YY]MMDDhhmm[.SS] for the whole day" {
    source "$REPO_ROOT/lib/common.sh"
    [ "$(sje_qacct_time 01/31/2024 begin)" = 202401310000 ]
    [ "$(sje_qacct_time 01/31/2024 end)" = 202401312359.59 ]
}

@test "UGE exporters pass qacct its own time format and ask for per-job records" {
    mock_all
    for script in export_uge_data.sh export_uge_comprehensive.sh; do
        rm -f "$MOCK_BIN/qacct.args" ./*.csv
        run_export "$script" 01/15/2024 01/31/2024
        [ "$status" -eq 0 ] || { echo "$script: $output"; return 1; }
        [ "$(cat "$MOCK_BIN/qacct.args")" = "-b 202401150000 -e 202401312359.59 -j" ]
        csv=$(ls ./uge_jobs_with_users_*.csv)
        [ "$(wc -l < "$csv")" -gt 1 ]
    done
}

@test "UGE exporter stops with a clear error when qacct fails" {
    printf '#!/bin/bash\necho "error: cannot read accounting file /site/path" >&2\nexit 1\n' > "$MOCK_BIN/qacct"
    chmod +x "$MOCK_BIN/qacct"
    for script in export_uge_data.sh export_uge_comprehensive.sh; do
        run_export "$script" 01/15/2024 01/15/2024
        [ "$status" -ne 0 ]
        [[ "$output" == *"qacct query failed"* ]]
        # qacct's own message (with its paths) only with VERBOSE=1
        [[ "$output" != *"/site/path"* ]]
        run env VERBOSE=1 PATH="$MOCK_BIN:$PATH" bash "$REPO_ROOT/$script" 01/15/2024 01/15/2024
        [[ "$output" == *"/site/path"* ]]
    done
}

# ---------------------------------------------------------------------------
# LSF bhist and bacct queries (#47)
# ---------------------------------------------------------------------------

@test "LSF exporters ask bhist for every user's jobs from every event log" {
    mock_all
    for script in export_lsf_data.sh export_lsf_comprehensive.sh; do
        rm -f "$MOCK_BIN/bhist.args" ./*.csv
        run_export "$script" 2024/01/15 2024/01/31
        [ "$status" -eq 0 ] || { echo "$script: $output"; return 1; }
        [ "$(head -1 "$MOCK_BIN/bhist.args")" = "-C 2024/01/15,2024/01/31 -l -n 0 -u all" ]
        csv=$(ls ./lsf_jobs_with_users_*.csv)
        [ "$(wc -l < "$csv")" -gt 1 ]
    done
}

@test "LSF exporters ask bhist for times with the year" {
    mock_all
    for script in export_lsf_data.sh export_lsf_comprehensive.sh; do
        rm -f "$MOCK_BIN/bhist.env" ./*.csv
        run_export "$script" 2024/01/15 2024/01/31
        [ "$status" -eq 0 ]
        [ "$(head -1 "$MOCK_BIN/bhist.env")" = "LSB_DISPLAY_YEAR=Y" ]
    done
}

@test "LSF exporter asks bacct for every user's jobs" {
    mock_all
    printf '#!/bin/bash\necho "$*" > "%s/bacct.args"\n' "$MOCK_BIN" > "$MOCK_BIN/bacct"
    chmod +x "$MOCK_BIN/bacct"
    run_export export_lsf_comprehensive.sh 2024/01/15 2024/01/31
    [ "$status" -eq 0 ]
    [ "$(cat "$MOCK_BIN/bacct.args")" = "-C 2024/01/15,2024/01/31 -l -u all" ]
}

@test "LSF exporter warns and logs when it can only export the caller's jobs" {
    cat > "$MOCK_BIN/bhist" <<MOCK
#!/bin/bash
if [[ "\$*" == *"-u all"* ]]; then
    echo "User permission denied" >&2
    exit 255
fi
cat "$FIXTURES/lsf/bhist_l.txt"
MOCK
    chmod +x "$MOCK_BIN/bhist"
    for script in export_lsf_data.sh export_lsf_comprehensive.sh; do
        rm -f "$SECURITY_LOG"
        run_export "$script" 2024/01/15 2024/01/15
        [ "$status" -eq 0 ]
        [[ "$output" == *"holds only your own jobs"* ]]
        grep -q "bhist -u all failed" "$SECURITY_LOG"
    done
}

@test "LSF exporter treats 'No matching job found' as an empty range" {
    printf '#!/bin/bash\necho "No matching job found" >&2\nexit 255\n' > "$MOCK_BIN/bhist"
    chmod +x "$MOCK_BIN/bhist"
    for script in export_lsf_data.sh export_lsf_comprehensive.sh; do
        rm -f ./*.csv
        run_export "$script" 2024/01/15 2024/01/15
        [ "$status" -eq 0 ] || { echo "$script: $output"; return 1; }
        [[ "$output" != *"holds only your own jobs"* ]]
        [[ "$output" == *"Export complete: 0 records"* ]]
    done
}
