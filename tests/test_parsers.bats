#!/usr/bin/env bats
# Unit tests for embedded Python parser blocks
# Each test extracts the parser from its script and runs it against fixture data.

load helpers.bash

setup() {
    TMPDIR=$(mktemp -d)
}

teardown() {
    rm -rf "$TMPDIR"
}

# run_python_block is defined in helpers.bash

# ---------------------------------------------------------------------------
# SLURM: export_with_users.sh parser
# ---------------------------------------------------------------------------

@test "SLURM parser: produces output CSV from sacct fixture" {
    run_python_block export_with_users.sh 1 \
        "$FIXTURES/slurm/sacct_parsable2.txt" \
        "$TMPDIR/slurm_out.csv" \
        slurm test-22.05
    [ -f "$TMPDIR/slurm_out.csv" ]
}

@test "SLURM parser: skips job step rows (.batch, .0)" {
    run_python_block export_with_users.sh 1 \
        "$FIXTURES/slurm/sacct_parsable2.txt" \
        "$TMPDIR/slurm_out.csv" \
        slurm test-22.05
    # Fixture has 19 jobs plus their step rows — expect one row per job
    assert_csv_rows "$TMPDIR/slurm_out.csv" 19
}

@test "SLURM parser: maps user field correctly" {
    run_python_block export_with_users.sh 1 \
        "$FIXTURES/slurm/sacct_parsable2.txt" \
        "$TMPDIR/slurm_out.csv" \
        slurm test-22.05
    assert_csv_field "$TMPDIR/slurm_out.csv" 1 user alice
}

@test "SLURM parser: detects GPU node type from AllocTRES" {
    run_python_block export_with_users.sh 1 \
        "$FIXTURES/slurm/sacct_parsable2.txt" \
        "$TMPDIR/slurm_out.csv" \
        slurm test-22.05
    assert_csv_field "$TMPDIR/slurm_out.csv" 1 node_type gpu
}

@test "SLURM parser: extracts gpu_count from TRES" {
    run_python_block export_with_users.sh 1 \
        "$FIXTURES/slurm/sacct_parsable2.txt" \
        "$TMPDIR/slurm_out.csv" \
        slurm test-22.05
    assert_csv_field "$TMPDIR/slurm_out.csv" 1 gpu_count 2
}

@test "SLURM parser: extracts gpu_types from TRES" {
    run_python_block export_with_users.sh 1 \
        "$FIXTURES/slurm/sacct_parsable2.txt" \
        "$TMPDIR/slurm_out.csv" \
        slurm test-22.05
    assert_csv_field "$TMPDIR/slurm_out.csv" 1 gpu_types v100:2
}

@test "SLURM parser: multi-GPU types sorted descending by count" {
    run_python_block export_with_users.sh 1 \
        "$FIXTURES/slurm/sacct_parsable2.txt" \
        "$TMPDIR/slurm_out.csv" \
        slurm test-22.05
    # Job 1004: gres/gpu:a100=2,gres/gpu:v100=2 — equal counts, alphabetical
    assert_csv_field "$TMPDIR/slurm_out.csv" 4 gpu_types "a100:2,v100:2"
}

@test "SLURM parser: compute job has empty gpu_count" {
    run_python_block export_with_users.sh 1 \
        "$FIXTURES/slurm/sacct_parsable2.txt" \
        "$TMPDIR/slurm_out.csv" \
        slurm test-22.05
    # Job 1003 (carol preprocess) has no GPU
    assert_csv_field "$TMPDIR/slurm_out.csv" 3 gpu_count ""
}

@test "SLURM parser: compute job has node_type=compute" {
    run_python_block export_with_users.sh 1 \
        "$FIXTURES/slurm/sacct_parsable2.txt" \
        "$TMPDIR/slurm_out.csv" \
        slurm test-22.05
    assert_csv_field "$TMPDIR/slurm_out.csv" 3 node_type compute
}

@test "SLURM parser: highmem partition gives node_type=highmem" {
    run_python_block export_with_users.sh 1 \
        "$FIXTURES/slurm/sacct_parsable2.txt" \
        "$TMPDIR/slurm_out.csv" \
        slurm test-22.05
    # Job 1005 (eve) is in highmem partition
    assert_csv_field "$TMPDIR/slurm_out.csv" 5 node_type highmem
}

@test "SLURM parser: converts MaxRSS KB to MB" {
    run_python_block export_with_users.sh 1 \
        "$FIXTURES/slurm/sacct_parsable2.txt" \
        "$TMPDIR/slurm_out.csv" \
        slurm test-22.05
    # Job 1001: MaxRSS=45231600K on the .batch step → 45231600/1024 = 44171 MB
    assert_csv_field "$TMPDIR/slurm_out.csv" 1 mem_used 44171
}

@test "SLURM parser: converts days-HH:MM:SS TotalCPU to seconds" {
    run_python_block export_with_users.sh 1 \
        "$FIXTURES/slurm/sacct_parsable2.txt" \
        "$TMPDIR/slurm_out.csv" \
        slurm test-22.05
    # Job 1003: TotalCPU=1-02:30:00 → 86400+9000 = 95400 (stored as float 95400.0)
    assert_csv_field "$TMPDIR/slurm_out.csv" 3 cpu_time_used 95400.0
}

@test "SLURM parser: failed job has correct status" {
    run_python_block export_with_users.sh 1 \
        "$FIXTURES/slurm/sacct_parsable2.txt" \
        "$TMPDIR/slurm_out.csv" \
        slurm test-22.05
    assert_csv_field "$TMPDIR/slurm_out.csv" 2 status FAILED
}

@test "SLURM parser: short job walltime correct" {
    run_python_block export_with_users.sh 1 \
        "$FIXTURES/slurm/sacct_parsable2.txt" \
        "$TMPDIR/slurm_out.csv" \
        slurm test-22.05
    # Job 1006 (frank): Elapsed=00:00:30 → 30 seconds (stored as float 30.0)
    assert_csv_field "$TMPDIR/slurm_out.csv" 6 walltime_used 30.0
}

@test "SLURM parser: INVALID TotalCPU produces empty cpu_time_used" {
    run_python_block export_with_users.sh 1 \
        "$FIXTURES/slurm/sacct_parsable2.txt" \
        "$TMPDIR/slurm_out.csv" \
        slurm test-22.05
    # Job 1007 (grace): TotalCPU=INVALID — should be empty, not a crash
    assert_csv_field "$TMPDIR/slurm_out.csv" 7 cpu_time_used ""
}

@test "SLURM parser: per-CPU ReqMem suffix moves to mem_req_basis" {
    run_python_block export_with_users.sh 1 \
        "$FIXTURES/slurm/sacct_parsable2.txt" \
        "$TMPDIR/slurm_out.csv" \
        slurm test-22.05
    # Job 1007 (grace): ReqMem=2Gc — 'c' means per CPU
    assert_csv_field "$TMPDIR/slurm_out.csv" 7 mem_req "2G"
    assert_csv_field "$TMPDIR/slurm_out.csv" 7 mem_req_basis per_cpu
}

@test "SLURM parser: scheduler column populated" {
    run_python_block export_with_users.sh 1 \
        "$FIXTURES/slurm/sacct_parsable2.txt" \
        "$TMPDIR/slurm_out.csv" \
        slurm test-22.05
    assert_csv_field "$TMPDIR/slurm_out.csv" 1 scheduler slurm
}

@test "SLURM parser: scheduler_version column populated" {
    run_python_block export_with_users.sh 1 \
        "$FIXTURES/slurm/sacct_parsable2.txt" \
        "$TMPDIR/slurm_out.csv" \
        slurm test-22.05
    assert_csv_field "$TMPDIR/slurm_out.csv" 1 scheduler_version test-22.05
}

# SLURM parser with a squeue snapshot taken at 2024-01-16T00:00:00 (#26).
# Output goes to $TMPDIR/slurm_out.csv, stderr to $TMPDIR/slurm_err.txt.
slurm_parse() {
    local fixture="${1:-$FIXTURES/slurm/sacct_parsable2.txt}"
    run_python_block export_with_users.sh 1 \
        "$fixture" "$TMPDIR/slurm_out.csv" slurm test-22.05 \
        "$FIXTURES/slurm/squeue_snapshot.txt" 2024-01-16T00:00:00 "" \
        2> "$TMPDIR/slurm_err.txt"
}

# Data row (1-based) of a job ID in the SLURM output
slurm_row() {
    python3 - "$TMPDIR/slurm_out.csv" "$1" << 'PYEOF'
import csv, sys
for i, r in enumerate(csv.DictReader(open(sys.argv[1])), 1):
    if r['job_id'] == sys.argv[2]:
        print(i)
PYEOF
}

slurm_field() {
    assert_csv_field "$TMPDIR/slurm_out.csv" "$(slurm_row "$1")" "$2" "$3"
}

# --- #19: memory use comes from step rows ---------------------------------

@test "SLURM parser: mem_used is the largest MaxRSS across steps" {
    slurm_parse
    # Job 1003: .batch 1000K, .extern 512K, .0 98304000K → 96000 MB
    slurm_field 1003 mem_used 96000
}

@test "SLURM parser: mem_used blank when no step recorded memory" {
    slurm_parse
    # Job 1007: site without jobacct_gather — steps carry no MaxRSS
    slurm_field 1007 mem_used ""
}

@test "SLURM parser: step MaxRSS of 0 does not hide a larger step" {
    slurm_parse
    # Job 1002: .batch 8192000K, .extern 0 → max is 8000
    slurm_field 1002 mem_used 8000
}

@test "SLURM parser: still one output row per job, no step IDs" {
    slurm_parse
    run python3 -c "
import csv
ids = [r['job_id'] for r in csv.DictReader(open('$TMPDIR/slurm_out.csv'))]
assert len(ids) == len(set(ids)), ids
assert not any('.' in i for i in ids), ids
"
    [ "$status" -eq 0 ]
}

@test "SLURM parser: mem_used_total from TRESUsageInTot on steps" {
    slurm_parse
    # Job 1003 step .0: TRESUsageInTot mem=196608000K → 192000 MB
    slurm_field 1003 mem_used_total 192000
}

@test "SLURM parser: MaxRSS with G suffix and fractional value" {
    slurm_parse
    # Job 1020+1 (hetjob component) step .0: MaxRSS=2.5G → 2560 MB
    slurm_field 1020+1 mem_used 2560
}

@test "SLURM parser: array task and hetjob components get their step usage" {
    slurm_parse
    slurm_field 1011_4 mem_used 2
    slurm_field 1020+0 mem_used 1024
}

@test "SLURM parser: step whose job row is missing is counted and skipped" {
    slurm_parse
    grep -q "1 step row(s) did not follow their job row" "$TMPDIR/slurm_err.txt"
    [ -z "$(slurm_row 3001)" ]
}

@test "SLURM parser: '|' inside a job name is rejoined, other fields stay aligned" {
    slurm_parse
    slurm_field 1012 job_name "a|b"
    slurm_field 1012 status COMPLETED
    slurm_field 1012 cpu_time_used 50.5
}

# --- #20: TotalCPU forms ---------------------------------------------------

@test "SLURM parser: TotalCPU MM:SS.mmm under a second (00:00.012)" {
    slurm_parse
    slurm_field 1006 cpu_time_used 0.012
}

@test "SLURM parser: TotalCPU MM:SS.mmm under an hour (38:12.417)" {
    slurm_parse
    slurm_field 1005 cpu_time_used 2292.417
}

@test "SLURM parser: TotalCPU HH:MM:SS (02:14:22)" {
    slurm_parse
    slurm_field 1001 cpu_time_used 8062.0
}

@test "SLURM parser: TotalCPU D-HH:MM:SS (1-02:30:00)" {
    slurm_parse
    slurm_field 1003 cpu_time_used 95400.0
}

@test "SLURM parser: TotalCPU 00:00:00 is zero, not blank" {
    slurm_parse
    slurm_field 1008 cpu_time_used 0.0
}

@test "SLURM parser: unparseable TotalCPU is counted and reported" {
    sed 's/|04:58.123|/|garbage|/' "$FIXTURES/slurm/sacct_parsable2.txt" > "$TMPDIR/bad.txt"
    slurm_parse "$TMPDIR/bad.txt"
    slurm_field 1002 cpu_time_used ""
    grep -q "1 TotalCPU value(s) could not be parsed" "$TMPDIR/slurm_err.txt"
}

@test "SLURM parser: INVALID TotalCPU is blank without a warning" {
    slurm_parse
    ! grep -q "could not be parsed" "$TMPDIR/slurm_err.txt"
}

# --- #21: field coverage ---------------------------------------------------

@test "SLURM parser: coverage summary counts every exported row" {
    slurm_parse
    grep -q "Field coverage (19 records)" "$TMPDIR/slurm_err.txt"
}

@test "SLURM parser: coverage percentages come from all rows" {
    slurm_parse
    # gpu_req is set on 5 of 19 jobs (26%), mem_used on 10 of 19 (52%)
    grep -qE "gpu_req +26% ← partial" "$TMPDIR/slurm_err.txt"
    grep -qE "mem_used +52%$" "$TMPDIR/slurm_err.txt"
}

@test "SLURM parser: column blank on every row shows 0% and is flagged" {
    run_python_block export_with_users.sh 1 \
        "$FIXTURES/slurm/sacct_parsable2.txt" "$TMPDIR/slurm_out.csv" slurm test \
        2> "$TMPDIR/slurm_err.txt"
    # No squeue snapshot, so 'runaway' is blank on every row
    grep -qE "runaway +0% ← empty" "$TMPDIR/slurm_err.txt"
}

@test "SLURM parser: empty sacct output writes a header and exits 0" {
    run run_python_block export_with_users.sh 1 \
        "$FIXTURES/slurm/sacct_empty.txt" "$TMPDIR/slurm_out.csv" slurm test
    [ "$status" -eq 0 ]
    [[ "$output" == *"No jobs found in the date range (0 records)"* ]]
    assert_csv_rows "$TMPDIR/slurm_out.csv" 0
    head -1 "$TMPDIR/slurm_out.csv" | grep -q '^scheduler,scheduler_version,user,'
}

# --- #23: eligible time, requested walltime and GPUs, wait reason ----------

@test "SLURM parser: eligible_time exported, blank when Unknown" {
    slurm_parse
    slurm_field 1008 eligible_time 2024-01-15T13:00:05
    slurm_field 1009 eligible_time ""
}

@test "SLURM parser: walltime_req is TimelimitRaw minutes in seconds" {
    slurm_parse
    slurm_field 1001 walltime_req 14400
}

@test "SLURM parser: walltime_req blank for UNLIMITED and Partition_Limit" {
    slurm_parse
    slurm_field 1008 walltime_req ""
    slurm_field 1009 walltime_req ""
}

@test "SLURM parser: gpu_req from ReqTRES for a job cancelled before start" {
    slurm_parse
    slurm_field 1010 gpu_req 2
    slurm_field 1010 gpu_count ""
}

@test "SLURM parser: wait_reason exported, blank for None" {
    slurm_parse
    slurm_field 1008 wait_reason Priority
    slurm_field 1009 wait_reason JobHeldUser
    slurm_field 1001 wait_reason ""
}

@test "SLURM parser: new columns are appended after the existing ones" {
    slurm_parse
    head -1 "$TMPDIR/slurm_out.csv" | grep -q ',gpu_count,gpu_types,node_type,eligible_time,walltime_req,gpu_req,wait_reason,mem_used_total,runaway'
}

# --- #26: runaway jobs -----------------------------------------------------

@test "SLURM parser: running job unknown to the controller is flagged" {
    slurm_parse
    slurm_field 2005 runaway yes
}

@test "SLURM parser: reused job ID with a different submit time is flagged" {
    slurm_parse
    slurm_field 2001 runaway yes
}

@test "SLURM parser: running job in the squeue snapshot is not flagged" {
    slurm_parse
    slurm_field 2002 runaway no
}

@test "SLURM parser: array task is matched on JobIDRaw" {
    slurm_parse
    slurm_field 1011_4 runaway no
}

@test "SLURM parser: job started just before the snapshot is not judged" {
    slurm_parse
    slurm_field 2003 runaway ""
}

@test "SLURM parser: job that ended between squeue and sacct is not flagged" {
    slurm_parse
    slurm_field 2004 runaway no
    slurm_field 2004 status COMPLETED
}

@test "SLURM parser: flagged rows keep their recorded status, end and walltime" {
    slurm_parse
    assert_csv_rows "$TMPDIR/slurm_out.csv" 19
    slurm_field 2005 status RUNNING
    slurm_field 2005 end_time Unknown
    slurm_field 2005 walltime_used 486000.0
}

@test "SLURM parser: runaway count and core-hours are reported" {
    slurm_parse
    # 2001: 16 CPUs x 9215990 s, 2005: 8 CPUs x 486000 s
    grep -q "Runaway check: 2 job(s) flagged as runaway (42040.0 core-hours)" "$TMPDIR/slurm_err.txt"
}

@test "SLURM parser: without a snapshot the runaway column is blank" {
    run_python_block export_with_users.sh 1 \
        "$FIXTURES/slurm/sacct_parsable2.txt" "$TMPDIR/slurm_out.csv" slurm test \
        "" 2024-01-16T00:00:00 "squeue failed or is not available" 2> "$TMPDIR/slurm_err.txt"
    flags=$(python3 -c "
import csv
print(''.join(r['runaway'] for r in csv.DictReader(open('$TMPDIR/slurm_out.csv'))))")
    [ -z "$flags" ]
    grep -q "Runaway check: not run (squeue failed or is not available)" "$TMPDIR/slurm_err.txt"
}

# ---------------------------------------------------------------------------
# LSF: export_lsf_comprehensive.sh parser
# ---------------------------------------------------------------------------

@test "LSF parser: produces output CSV from bhist fixture" {
    run_python_block export_lsf_comprehensive.sh 1 \
        "$FIXTURES/lsf/bhist_l.txt" \
        /dev/null \
        "$TMPDIR/lsf_out.csv" \
        false \
        lsf test-10.1
    [ -f "$TMPDIR/lsf_out.csv" ]
}

@test "LSF parser: parses 3 job records" {
    run_python_block export_lsf_comprehensive.sh 1 \
        "$FIXTURES/lsf/bhist_l.txt" \
        /dev/null \
        "$TMPDIR/lsf_out.csv" \
        false \
        lsf test-10.1
    assert_csv_rows "$TMPDIR/lsf_out.csv" 3
}

@test "LSF parser: maps user field" {
    run_python_block export_lsf_comprehensive.sh 1 \
        "$FIXTURES/lsf/bhist_l.txt" \
        /dev/null \
        "$TMPDIR/lsf_out.csv" \
        false \
        lsf test-10.1
    assert_csv_field "$TMPDIR/lsf_out.csv" 1 user alice
}

@test "LSF parser: maps group field" {
    run_python_block export_lsf_comprehensive.sh 1 \
        "$FIXTURES/lsf/bhist_l.txt" \
        /dev/null \
        "$TMPDIR/lsf_out.csv" \
        false \
        lsf test-10.1
    assert_csv_field "$TMPDIR/lsf_out.csv" 1 group physics
}

@test "LSF parser: maps queue field" {
    run_python_block export_lsf_comprehensive.sh 1 \
        "$FIXTURES/lsf/bhist_l.txt" \
        /dev/null \
        "$TMPDIR/lsf_out.csv" \
        false \
        lsf test-10.1
    assert_csv_field "$TMPDIR/lsf_out.csv" 1 queue gpu
}

@test "LSF parser: maps account from Project Name" {
    run_python_block export_lsf_comprehensive.sh 1 \
        "$FIXTURES/lsf/bhist_l.txt" \
        /dev/null \
        "$TMPDIR/lsf_out.csv" \
        false \
        lsf test-10.1
    assert_csv_field "$TMPDIR/lsf_out.csv" 1 account proj_a
}

@test "LSF parser: parses cpus_req from Processors Requested" {
    run_python_block export_lsf_comprehensive.sh 1 \
        "$FIXTURES/lsf/bhist_l.txt" \
        /dev/null \
        "$TMPDIR/lsf_out.csv" \
        false \
        lsf test-10.1
    assert_csv_field "$TMPDIR/lsf_out.csv" 1 cpus_req 16
}

@test "LSF parser: parses mem_req from Requested Resources" {
    run_python_block export_lsf_comprehensive.sh 1 \
        "$FIXTURES/lsf/bhist_l.txt" \
        /dev/null \
        "$TMPDIR/lsf_out.csv" \
        false \
        lsf test-10.1
    assert_csv_field "$TMPDIR/lsf_out.csv" 1 mem_req 65536
}

@test "LSF parser: parses MAX MEM to mem_used in MB" {
    run_python_block export_lsf_comprehensive.sh 1 \
        "$FIXTURES/lsf/bhist_l.txt" \
        /dev/null \
        "$TMPDIR/lsf_out.csv" \
        false \
        lsf test-10.1
    assert_csv_field "$TMPDIR/lsf_out.csv" 1 mem_used 44171
}

@test "LSF parser: EXIT job has correct status" {
    run_python_block export_lsf_comprehensive.sh 1 \
        "$FIXTURES/lsf/bhist_l.txt" \
        /dev/null \
        "$TMPDIR/lsf_out.csv" \
        false \
        lsf test-10.1
    assert_csv_field "$TMPDIR/lsf_out.csv" 2 status EXIT
}

@test "LSF parser: parses submit_time to ISO format" {
    run_python_block export_lsf_comprehensive.sh 1 \
        "$FIXTURES/lsf/bhist_l.txt" \
        /dev/null \
        "$TMPDIR/lsf_out.csv" \
        false \
        lsf test-10.1
    assert_csv_field "$TMPDIR/lsf_out.csv" 1 submit_time "2024-01-15 08:00:00"
}

@test "LSF parser: parses nodelist from Execution Hosts" {
    run_python_block export_lsf_comprehensive.sh 1 \
        "$FIXTURES/lsf/bhist_l.txt" \
        /dev/null \
        "$TMPDIR/lsf_out.csv" \
        false \
        lsf test-10.1
    assert_csv_field "$TMPDIR/lsf_out.csv" 1 nodelist gpu-node01
}

@test "LSF parser: scheduler column populated" {
    run_python_block export_lsf_comprehensive.sh 1 \
        "$FIXTURES/lsf/bhist_l.txt" \
        /dev/null \
        "$TMPDIR/lsf_out.csv" \
        false \
        lsf test-10.1
    assert_csv_field "$TMPDIR/lsf_out.csv" 1 scheduler lsf
}

@test "LSF parser: scheduler_version column populated" {
    run_python_block export_lsf_comprehensive.sh 1 \
        "$FIXTURES/lsf/bhist_l.txt" \
        /dev/null \
        "$TMPDIR/lsf_out.csv" \
        false \
        lsf test-10.1
    assert_csv_field "$TMPDIR/lsf_out.csv" 1 scheduler_version test-10.1
}

# ---------------------------------------------------------------------------
# LSF 9.x compatibility: Submit Time, Memory Utilized, Finish Time, Done,
# space-padded single-digit day dates
# ---------------------------------------------------------------------------

@test "LSF 9.x parser: handles Submit Time field name" {
    run_python_block export_lsf_comprehensive.sh 1 \
        "$FIXTURES/lsf/bhist_l_9x.txt" \
        /dev/null \
        "$TMPDIR/lsf_9x_out.csv" \
        false \
        lsf test-9.1
    assert_csv_field "$TMPDIR/lsf_9x_out.csv" 1 submit_time "2024-01-15 10:00:00"
}

@test "LSF 9.x parser: handles Memory Utilized field name" {
    run_python_block export_lsf_comprehensive.sh 1 \
        "$FIXTURES/lsf/bhist_l_9x.txt" \
        /dev/null \
        "$TMPDIR/lsf_9x_out.csv" \
        false \
        lsf test-9.1
    # frank's job: Memory Utilized: 28672 MB
    assert_csv_field "$TMPDIR/lsf_9x_out.csv" 1 mem_used 28672
}

@test "LSF 9.x parser: handles Finish Time field name" {
    run_python_block export_lsf_comprehensive.sh 1 \
        "$FIXTURES/lsf/bhist_l_9x.txt" \
        /dev/null \
        "$TMPDIR/lsf_9x_out.csv" \
        false \
        lsf test-9.1
    assert_csv_field "$TMPDIR/lsf_9x_out.csv" 2 end_time "2024-01-01 09:03:45"
}

@test "LSF 9.x parser: handles Done field name" {
    run_python_block export_lsf_comprehensive.sh 1 \
        "$FIXTURES/lsf/bhist_l_9x.txt" \
        /dev/null \
        "$TMPDIR/lsf_9x_out.csv" \
        false \
        lsf test-9.1
    assert_csv_field "$TMPDIR/lsf_9x_out.csv" 1 end_time "2024-01-15 12:02:15"
}

@test "LSF 9.x parser: handles space-padded single-digit day in date" {
    run_python_block export_lsf_comprehensive.sh 1 \
        "$FIXTURES/lsf/bhist_l_9x.txt" \
        /dev/null \
        "$TMPDIR/lsf_9x_out.csv" \
        false \
        lsf test-9.1
    # grace's job: "Mon Jan  1 09:00:00 2024" — double-space before day
    assert_csv_field "$TMPDIR/lsf_9x_out.csv" 2 submit_time "2024-01-01 09:00:00"
}

@test "LSF 9.x parser: parses 2 job records" {
    run_python_block export_lsf_comprehensive.sh 1 \
        "$FIXTURES/lsf/bhist_l_9x.txt" \
        /dev/null \
        "$TMPDIR/lsf_9x_out.csv" \
        false \
        lsf test-9.1
    assert_csv_rows "$TMPDIR/lsf_9x_out.csv" 2
}

# ---------------------------------------------------------------------------
# LSF: export_lsf_cluster_config.sh parser (bhosts + lshosts)
# ---------------------------------------------------------------------------

@test "LSF cluster config parser: produces CSV from bhosts+lshosts fixtures" {
    run_python_block export_lsf_cluster_config.sh 1 \
        "$FIXTURES/lsf/bhosts_w.txt" \
        "$FIXTURES/lsf/lshosts_w.txt" \
        /dev/null \
        "$TMPDIR/lsf_config.csv"
    [ -f "$TMPDIR/lsf_config.csv" ]
}

@test "LSF cluster config parser: parses 8 hosts" {
    run_python_block export_lsf_cluster_config.sh 1 \
        "$FIXTURES/lsf/bhosts_w.txt" \
        "$FIXTURES/lsf/lshosts_w.txt" \
        /dev/null \
        "$TMPDIR/lsf_config.csv"
    assert_csv_rows "$TMPDIR/lsf_config.csv" 8
}

@test "LSF cluster config parser: enriches CPU count from lshosts" {
    run_python_block export_lsf_cluster_config.sh 1 \
        "$FIXTURES/lsf/bhosts_w.txt" \
        "$FIXTURES/lsf/lshosts_w.txt" \
        /dev/null \
        "$TMPDIR/lsf_config.csv"
    # gpu-node01: lshosts shows ncpus=32
    assert_csv_field "$TMPDIR/lsf_config.csv" 1 cpus 32
}

@test "LSF cluster config parser: enriches memory_mb from lshosts" {
    run_python_block export_lsf_cluster_config.sh 1 \
        "$FIXTURES/lsf/bhosts_w.txt" \
        "$FIXTURES/lsf/lshosts_w.txt" \
        /dev/null \
        "$TMPDIR/lsf_config.csv"
    assert_csv_field "$TMPDIR/lsf_config.csv" 1 memory_mb 262144
}

@test "LSF 9.x cluster config parser: handles 7-column lshosts (no ncores/nthreads)" {
    run_python_block export_lsf_cluster_config.sh 1 \
        "$FIXTURES/lsf/bhosts_w.txt" \
        "$FIXTURES/lsf/lshosts_w_9x.txt" \
        /dev/null \
        "$TMPDIR/lsf_config_9x.csv"
    [ -f "$TMPDIR/lsf_config_9x.csv" ]
    # gpu-node01: ncpus=32, memory=262144 from 7-col format
    assert_csv_field "$TMPDIR/lsf_config_9x.csv" 1 cpus 32
    assert_csv_field "$TMPDIR/lsf_config_9x.csv" 1 memory_mb 262144
}

# ---------------------------------------------------------------------------
# PBS: export_pbs_data.sh parser
# ---------------------------------------------------------------------------

@test "PBS parser: produces output CSV from accounting log fixture" {
    run_python_block export_pbs_data.sh 1 \
        "$FIXTURES/pbs" \
        "20240115" \
        "20240115" \
        "$TMPDIR/pbs_out.csv" \
        pbs "test-21.0"
    [ -f "$TMPDIR/pbs_out.csv" ]
}

@test "PBS parser: parses 3 completed/exited jobs" {
    run_python_block export_pbs_data.sh 1 \
        "$FIXTURES/pbs" \
        "20240115" \
        "20240115" \
        "$TMPDIR/pbs_out.csv" \
        pbs "test-21.0"
    assert_csv_rows "$TMPDIR/pbs_out.csv" 3
}

@test "PBS parser: maps user field" {
    run_python_block export_pbs_data.sh 1 \
        "$FIXTURES/pbs" \
        "20240115" \
        "20240115" \
        "$TMPDIR/pbs_out.csv" \
        pbs "test-21.0"
    assert_csv_field "$TMPDIR/pbs_out.csv" 1 user alice
}

@test "PBS parser: maps exit_status 0 for successful job" {
    run_python_block export_pbs_data.sh 1 \
        "$FIXTURES/pbs" \
        "20240115" \
        "20240115" \
        "$TMPDIR/pbs_out.csv" \
        pbs "test-21.0"
    assert_csv_field "$TMPDIR/pbs_out.csv" 1 exit_status 0
}

@test "PBS parser: maps exit_status 1 for failed job" {
    run_python_block export_pbs_data.sh 1 \
        "$FIXTURES/pbs" \
        "20240115" \
        "20240115" \
        "$TMPDIR/pbs_out.csv" \
        pbs "test-21.0"
    assert_csv_field "$TMPDIR/pbs_out.csv" 2 exit_status 1
}

@test "PBS parser: scheduler column populated" {
    run_python_block export_pbs_data.sh 1 \
        "$FIXTURES/pbs" "20240115" "20240115" \
        "$TMPDIR/pbs_out.csv" pbs "test-21.0"
    assert_csv_field "$TMPDIR/pbs_out.csv" 1 scheduler pbs
}

# ---------------------------------------------------------------------------
# UGE: export_uge_data.sh parser
# ---------------------------------------------------------------------------

@test "UGE parser: produces output CSV from qacct fixture" {
    run_python_block export_uge_data.sh 1 \
        "$FIXTURES/uge/qacct.txt" \
        "$TMPDIR/uge_out.csv" \
        uge "test-8.6"
    [ -f "$TMPDIR/uge_out.csv" ]
}

@test "UGE parser: parses 3 job records" {
    run_python_block export_uge_data.sh 1 \
        "$FIXTURES/uge/qacct.txt" \
        "$TMPDIR/uge_out.csv" \
        uge "test-8.6"
    assert_csv_rows "$TMPDIR/uge_out.csv" 3
}

@test "UGE parser: maps owner to user field" {
    run_python_block export_uge_data.sh 1 \
        "$FIXTURES/uge/qacct.txt" \
        "$TMPDIR/uge_out.csv" \
        uge "test-8.6"
    assert_csv_field "$TMPDIR/uge_out.csv" 1 user alice
}

@test "UGE parser: maps group field" {
    run_python_block export_uge_data.sh 1 \
        "$FIXTURES/uge/qacct.txt" \
        "$TMPDIR/uge_out.csv" \
        uge "test-8.6"
    assert_csv_field "$TMPDIR/uge_out.csv" 1 group physics
}

@test "UGE parser: maps slots field" {
    run_python_block export_uge_data.sh 1 \
        "$FIXTURES/uge/qacct.txt" \
        "$TMPDIR/uge_out.csv" \
        uge "test-8.6"
    # UGE parser uses 'slots' column name (not 'cpus')
    assert_csv_field "$TMPDIR/uge_out.csv" 1 slots 16
}

@test "UGE parser: maps exit_status" {
    run_python_block export_uge_data.sh 1 \
        "$FIXTURES/uge/qacct.txt" \
        "$TMPDIR/uge_out.csv" \
        uge "test-8.6"
    assert_csv_field "$TMPDIR/uge_out.csv" 2 exit_status 1
}

@test "UGE parser: maps queue name" {
    run_python_block export_uge_data.sh 1 \
        "$FIXTURES/uge/qacct.txt" \
        "$TMPDIR/uge_out.csv" \
        uge "test-8.6"
    assert_csv_field "$TMPDIR/uge_out.csv" 1 queue gpu.q
}

@test "UGE parser: scheduler column populated" {
    run_python_block export_uge_data.sh 1 \
        "$FIXTURES/uge/qacct.txt" "$TMPDIR/uge_out.csv" uge "test-8.6"
    assert_csv_field "$TMPDIR/uge_out.csv" 1 scheduler uge
}

@test "UGE parser: walltime from ru_wallclock field" {
    run_python_block export_uge_data.sh 1 \
        "$FIXTURES/uge/qacct.txt" "$TMPDIR/uge_out.csv" uge "test-8.6"
    # alice job 1001: ru_wallclock=8118 — check walltime_used if script reads it
    # (export_uge_data.sh uses maxvmem/ru_maxrss for mem, doesn't parse wallclock)
    # Just verify it doesn't crash on the field
    [ -f "$TMPDIR/uge_out.csv" ]
}

# ---------------------------------------------------------------------------
# HTCondor: export_htcondor_data.sh parser
# ---------------------------------------------------------------------------

@test "HTCondor parser: produces output CSV from condor_history fixture" {
    run_python_block export_htcondor_data.sh 1 \
        "$FIXTURES/htcondor/condor_history.txt" \
        "$TMPDIR/condor_out.csv" \
        htcondor "test-10.0"
    [ -f "$TMPDIR/condor_out.csv" ]
}

@test "HTCondor parser: parses 6 job records" {
    run_python_block export_htcondor_data.sh 1 \
        "$FIXTURES/htcondor/condor_history.txt" \
        "$TMPDIR/condor_out.csv" \
        htcondor "test-10.0"
    assert_csv_rows "$TMPDIR/condor_out.csv" 6
}

@test "HTCondor parser: maps Owner to user" {
    run_python_block export_htcondor_data.sh 1 \
        "$FIXTURES/htcondor/condor_history.txt" \
        "$TMPDIR/condor_out.csv" \
        htcondor "test-10.0"
    assert_csv_field "$TMPDIR/condor_out.csv" 1 user alice
}

@test "HTCondor parser: sets account from AcctGroup" {
    run_python_block export_htcondor_data.sh 1 \
        "$FIXTURES/htcondor/condor_history.txt" \
        "$TMPDIR/condor_out.csv" \
        htcondor "test-10.0"
    assert_csv_field "$TMPDIR/condor_out.csv" 1 account "physics.alice"
}

@test "HTCondor parser: extracts group from AccountingGroup dot-notation" {
    run_python_block export_htcondor_data.sh 1 \
        "$FIXTURES/htcondor/condor_history.txt" \
        "$TMPDIR/condor_out.csv" \
        htcondor "test-10.0"
    # AccountingGroup=physics.alice → group=physics
    assert_csv_field "$TMPDIR/condor_out.csv" 1 group physics
}

@test "HTCondor parser: maps RequestCpus to cpus_req" {
    run_python_block export_htcondor_data.sh 1 \
        "$FIXTURES/htcondor/condor_history.txt" \
        "$TMPDIR/condor_out.csv" \
        htcondor "test-10.0"
    assert_csv_field "$TMPDIR/condor_out.csv" 1 cpus_req 16
}

@test "HTCondor parser: maps RequestMemory to mem_req" {
    run_python_block export_htcondor_data.sh 1 \
        "$FIXTURES/htcondor/condor_history.txt" \
        "$TMPDIR/condor_out.csv" \
        htcondor "test-10.0"
    assert_csv_field "$TMPDIR/condor_out.csv" 1 mem_req 65536
}

@test "HTCondor parser: maps ClusterId.ProcId to job_id" {
    run_python_block export_htcondor_data.sh 1 \
        "$FIXTURES/htcondor/condor_history.txt" \
        "$TMPDIR/condor_out.csv" \
        htcondor "test-10.0"
    assert_csv_field "$TMPDIR/condor_out.csv" 1 job_id "1001.0"
}

@test "HTCondor parser: scheduler column populated" {
    run_python_block export_htcondor_data.sh 1 \
        "$FIXTURES/htcondor/condor_history.txt" \
        "$TMPDIR/condor_out.csv" htcondor "test-10.0"
    assert_csv_field "$TMPDIR/condor_out.csv" 1 scheduler htcondor
}

@test "HTCondor parser: RequestGPUs captured" {
    run_python_block export_htcondor_data.sh 1 \
        "$FIXTURES/htcondor/condor_history.txt" \
        "$TMPDIR/condor_out.csv" htcondor "test-10.0"
    # alice job 1001.0: RequestGPUs=2
    assert_csv_field "$TMPDIR/condor_out.csv" 1 gpu_req 2
}

@test "HTCondor parser: RequestGPUs undefined gives empty gpu_req" {
    run_python_block export_htcondor_data.sh 1 \
        "$FIXTURES/htcondor/condor_history.txt" \
        "$TMPDIR/condor_out.csv" htcondor "test-10.0"
    # carol job 1003.0: RequestGPUs=undefined
    assert_csv_field "$TMPDIR/condor_out.csv" 3 gpu_req ""
}

@test "HTCondor parser: CompletionDate 0 gives empty end_time" {
    run_python_block export_htcondor_data.sh 1 \
        "$FIXTURES/htcondor/condor_history.txt" \
        "$TMPDIR/condor_out.csv" htcondor "test-10.0"
    # eve job 1005.0: CompletionDate=0 (held/never completed)
    assert_csv_field "$TMPDIR/condor_out.csv" 6 end_time ""
}

# ---------------------------------------------------------------------------
# #25: values the scheduler didn't report stay blank, in every exporter
# ---------------------------------------------------------------------------

@test "No made-up values: SLURM leaves missing group, CPUs and nodes blank" {
    run_python_block export_with_users.sh 1 \
        "$FIXTURES/slurm/sacct_missing.txt" "$TMPDIR/out.csv" slurm 20.11.9
    assert_csv_field "$TMPDIR/out.csv" 1 group ""
    assert_csv_field "$TMPDIR/out.csv" 1 cpus_req ""
    assert_csv_field "$TMPDIR/out.csv" 1 nodes ""
}

@test "No made-up values: SLURM 64Gn, 64G and 2Gc can be told apart (Slurm < 21.08)" {
    run_python_block export_with_users.sh 1 \
        "$FIXTURES/slurm/sacct_missing.txt" "$TMPDIR/out.csv" slurm 20.11.9
    assert_csv_field "$TMPDIR/out.csv" 1 mem_req 64G
    assert_csv_field "$TMPDIR/out.csv" 1 mem_req_basis per_node
    assert_csv_field "$TMPDIR/out.csv" 2 mem_req 64G
    assert_csv_field "$TMPDIR/out.csv" 2 mem_req_basis ""
    assert_csv_field "$TMPDIR/out.csv" 3 mem_req 2G
    assert_csv_field "$TMPDIR/out.csv" 3 mem_req_basis per_cpu
}

@test "No made-up values: SLURM >= 21.08 ReqMem without suffix is the job total" {
    run_python_block export_with_users.sh 1 \
        "$FIXTURES/slurm/sacct_missing.txt" "$TMPDIR/out.csv" slurm 23.02.6
    assert_csv_field "$TMPDIR/out.csv" 2 mem_req_basis job
}

@test "No made-up values: LSF leaves missing group, CPUs and nodes blank" {
    run_python_block export_lsf_comprehensive.sh 1 \
        "$FIXTURES/lsf/bhist_missing.txt" /dev/null "$TMPDIR/out.csv" false lsf test
    assert_csv_field "$TMPDIR/out.csv" 1 group ""
    assert_csv_field "$TMPDIR/out.csv" 1 cpus_req ""
    assert_csv_field "$TMPDIR/out.csv" 1 nodes ""
}

@test "No made-up values: PBS comprehensive leaves missing group, CPUs and nodes blank" {
    run_python_block export_pbs_comprehensive.sh 1 \
        pbs "PBS Pro" test "$FIXTURES/pbs_missing/20240116" "$TMPDIR/out.csv"
    assert_csv_field "$TMPDIR/out.csv" 1 group ""
    assert_csv_field "$TMPDIR/out.csv" 1 cpus_req ""
    assert_csv_field "$TMPDIR/out.csv" 1 nodes ""
}

@test "No made-up values: PBS comprehensive counts nodes from exec_host when nodect is missing" {
    run_python_block export_pbs_comprehensive.sh 1 \
        pbs "PBS Pro" test "$FIXTURES/pbs_missing/20240116" "$TMPDIR/out.csv"
    # Job 2003: exec_host=n3/0+n4/0, no Resource_List
    assert_csv_field "$TMPDIR/out.csv" 3 nodes 2
}

@test "No made-up values: PBS data leaves missing CPUs and nodes blank" {
    run_python_block export_pbs_data.sh 1 \
        "$FIXTURES/pbs_missing" 20240116 20240116 "$TMPDIR/out.csv" pbs test
    assert_csv_field "$TMPDIR/out.csv" 1 cpus ""
    assert_csv_field "$TMPDIR/out.csv" 1 nodes ""
}

@test "No made-up values: PBS data doesn't read a Torque node spec as a CPU count" {
    run_python_block export_pbs_data.sh 1 \
        "$FIXTURES/pbs_missing" 20240116 20240116 "$TMPDIR/out.csv" pbs test
    # Job 2002: Resource_List.nodes=2:ppn=8, no Resource_List.ncpus
    assert_csv_field "$TMPDIR/out.csv" 2 cpus ""
}

@test "No made-up values: UGE comprehensive leaves missing group and CPUs blank" {
    run_python_block export_uge_comprehensive.sh 1 \
        "$FIXTURES/uge/qacct_missing.txt" "$FIXTURES/uge/pe_config.txt" "$TMPDIR/out.csv" uge GE test
    assert_csv_field "$TMPDIR/out.csv" 1 group ""
    assert_csv_field "$TMPDIR/out.csv" 1 cpus_req ""
}

@test "No made-up values: UGE nodes only when known, estimate in its own column" {
    run_python_block export_uge_comprehensive.sh 1 \
        "$FIXTURES/uge/qacct_missing.txt" "$FIXTURES/uge/pe_config.txt" "$TMPDIR/out.csv" uge GE test
    # 3001: no PE → 1 node, not an estimate
    assert_csv_field "$TMPDIR/out.csv" 1 nodes 1
    assert_csv_field "$TMPDIR/out.csv" 1 nodes_estimated ""
    # 3002: 96 slots, fill_up → layout unknown, estimate only
    assert_csv_field "$TMPDIR/out.csv" 2 nodes ""
    assert_csv_field "$TMPDIR/out.csv" 2 nodes_estimated 4
    # 3003: SMP PE → 1 node
    assert_csv_field "$TMPDIR/out.csv" 3 nodes 1
    # 3004: granted_pe not reported → unknown
    assert_csv_field "$TMPDIR/out.csv" 4 nodes ""
    assert_csv_field "$TMPDIR/out.csv" 4 nodes_estimated ""
}

@test "No made-up values: UGE without PE config puts small PE jobs in nodes_estimated" {
    run_python_block export_uge_comprehensive.sh 1 \
        "$FIXTURES/uge/qacct_missing.txt" /dev/null "$TMPDIR/out.csv" uge GE test
    # 3003: 8 slots, smp, but no PE config to say it's SMP
    assert_csv_field "$TMPDIR/out.csv" 3 nodes ""
    assert_csv_field "$TMPDIR/out.csv" 3 nodes_estimated 1
}

@test "No made-up values: UGE data leaves missing slots and PE-job nodes blank" {
    run_python_block export_uge_data.sh 1 \
        "$FIXTURES/uge/qacct_missing.txt" "$TMPDIR/out.csv" uge test
    assert_csv_field "$TMPDIR/out.csv" 1 slots ""
    assert_csv_field "$TMPDIR/out.csv" 1 nodes 1
    assert_csv_field "$TMPDIR/out.csv" 2 nodes ""
}

@test "No made-up values: UGE data puts maxvmem in mem_used, not mem_req" {
    run_python_block export_uge_data.sh 1 \
        "$FIXTURES/uge/qacct.txt" "$TMPDIR/out.csv" uge test
    assert_csv_field "$TMPDIR/out.csv" 1 mem_req ""
    # maxvmem 52.000G, in MB (#31)
    assert_csv_field "$TMPDIR/out.csv" 1 mem_used 53248
}

# ---------------------------------------------------------------------------
# UGE: qacct memory values (#31)
# ---------------------------------------------------------------------------
# qacct_memory.txt has one job per way qacct prints maxvmem and ru_maxrss.

# Expected mem_used (MB) for jobs 4001-4007, in order.
UGE_MEM_EXPECTED=(
    1015     # 4001 maxvmem 1015.188M (SGE, OGS, Univa/Altair)
    2538     # 4002 maxvmem 2.479GB (Son of Grid Engine)
    53247    # 4003 maxvmem 55834214400.000: plain number is bytes (53247.66 MB)
    990      # 4004 maxvmem 0.000, so ru_maxrss 1014384 (KB)
    7        # 4005 maxvmem 0.000B, so ru_maxrss 7.004KB (SoGE: 7.004 * 1024 KB)
    ""       # 4006 nothing collected: blank, not 0
    1572864  # 4007 maxvmem 1.500T
)

@test "UGE memory: comprehensive exporter converts every qacct format to MB" {
    run_python_block export_uge_comprehensive.sh 1 \
        "$FIXTURES/uge/qacct_memory.txt" /dev/null "$TMPDIR/out.csv" uge GE test
    local i
    for i in "${!UGE_MEM_EXPECTED[@]}"; do
        assert_csv_field "$TMPDIR/out.csv" $((i + 1)) mem_used "${UGE_MEM_EXPECTED[$i]}"
    done
}

@test "UGE memory: data exporter converts every qacct format to MB" {
    run_python_block export_uge_data.sh 1 \
        "$FIXTURES/uge/qacct_memory.txt" "$TMPDIR/out.csv" uge test
    local i
    for i in "${!UGE_MEM_EXPECTED[@]}"; do
        assert_csv_field "$TMPDIR/out.csv" $((i + 1)) mem_used "${UGE_MEM_EXPECTED[$i]}"
    done
}

@test "UGE memory: both exporters agree on the main fixture" {
    run_python_block export_uge_comprehensive.sh 1 \
        "$FIXTURES/uge/qacct.txt" /dev/null "$TMPDIR/comp.csv" uge GE test
    run_python_block export_uge_data.sh 1 \
        "$FIXTURES/uge/qacct.txt" "$TMPDIR/data.csv" uge test
    # maxvmem 52.000G, 10.000G, 100.000G
    for row_value in "1 53248" "2 10240" "3 102400"; do
        set -- $row_value
        assert_csv_field "$TMPDIR/comp.csv" "$1" mem_used "$2"
        assert_csv_field "$TMPDIR/data.csv" "$1" mem_used "$2"
    done
}

@test "No made-up values: HTCondor leaves missing group, CPUs and nodes blank" {
    run_python_block export_htcondor_data.sh 1 \
        "$FIXTURES/htcondor/condor_history_missing.txt" "$TMPDIR/out.csv" htcondor test
    assert_csv_field "$TMPDIR/out.csv" 1 group ""
    assert_csv_field "$TMPDIR/out.csv" 1 cpus_req ""
    assert_csv_field "$TMPDIR/out.csv" 1 nodes ""
}

@test "No made-up values: HTCondor never writes the string 'undefined'" {
    run_python_block export_htcondor_data.sh 1 \
        "$FIXTURES/htcondor/condor_history_missing.txt" "$TMPDIR/out.csv" htcondor test
    ! grep -q undefined "$TMPDIR/out.csv"
}

@test "No made-up values: no exporter fills in 'unknown' or a default of 1" {
    for script in export_with_users.sh export_lsf_comprehensive.sh export_pbs_comprehensive.sh \
                  export_pbs_data.sh export_uge_comprehensive.sh export_uge_data.sh export_htcondor_data.sh; do
        if grep -nE "= *'unknown'$|\] *= *'1'$|get\([^)]*, *'1'\)" "$REPO_ROOT/$script" \
            | grep -v "rec\['nodes'\] = '1'" ; then
            echo "default found in $script" >&2
            return 1
        fi
    done
}

# ---------------------------------------------------------------------------
# PBS accounting fields read from real E records (#54)
# ---------------------------------------------------------------------------

@test "PBS comprehensive: end_time comes from the E record (end= or its timestamp)" {
    run_python_block export_pbs_comprehensive.sh 1 \
        pbs "PBS Pro" test "$FIXTURES/pbs/20240115" "$TMPDIR/out.csv"
    for row in 1 2 3; do
        value=$(python3 -I -c 'import csv,sys; print(list(csv.DictReader(open(sys.argv[1])))[int(sys.argv[2])-1]["end_time"])' "$TMPDIR/out.csv" "$row")
        [[ "$value" =~ ^2024-01-1[56]\ [0-9]{2}:[0-9]{2}:[0-9]{2}$ ]] || { echo "row $row: '$value'"; return 1; }
    done
}

@test "PBS comprehensive: cpus_alloc counts Torque CPU ranges in exec_host" {
    run_python_block export_pbs_comprehensive.sh 1 \
        pbs "PBS Pro" test "$FIXTURES/pbs/20240115" "$TMPDIR/out.csv"
    # exec_host=node101/0-31+node102/0-31
    assert_csv_field "$TMPDIR/out.csv" 1 cpus_alloc 64
    assert_csv_field "$TMPDIR/out.csv" 1 nodelist "node101,node102"
}

@test "PBS data: end_time comes from the E record" {
    run_python_block export_pbs_data.sh 1 "$FIXTURES/pbs" 20240115 20240115 "$TMPDIR/out.csv" pbs test
    value=$(python3 -I -c 'import csv,sys; print(next(csv.DictReader(open(sys.argv[1])))["end_time"])' "$TMPDIR/out.csv")
    [ -n "$value" ]
}
