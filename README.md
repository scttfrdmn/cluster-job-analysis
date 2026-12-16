# Scheduler Data Export

[![License](https://img.shields.io/badge/License-Apache%202.0-blue.svg)](LICENSE)
[![Python](https://img.shields.io/badge/Python-3.6+-green.svg)](https://www.python.org/)
[![Bash](https://img.shields.io/badge/Bash-3.2+-orange.svg)](https://www.gnu.org/software/bash/)
[![Code Style](https://img.shields.io/badge/Code%20Style-Ruff-black.svg)](https://github.com/astral-sh/ruff)

[![Security Checks](https://github.com/scttfrdmn/scheduler-job-export/actions/workflows/security.yml/badge.svg)](https://github.com/scttfrdmn/scheduler-job-export/actions/workflows/security.yml)
[![Test Matrix](https://github.com/scttfrdmn/scheduler-job-export/actions/workflows/tests.yml/badge.svg)](https://github.com/scttfrdmn/scheduler-job-export/actions/workflows/tests.yml)
[![Known Vulnerabilities](https://snyk.io/test/github/scttfrdmn/scheduler-job-export/badge.svg)](https://snyk.io/test/github/scttfrdmn/scheduler-job-export)

Scripts for collecting **job history** and **cluster configuration** from HPC schedulers.

**Supported Schedulers:** SLURM, IBM Spectrum LSF, PBS/Torque, UGE/SGE, HTCondor

---

## Quick Start

Run the scripts from a checkout of this repository, or copy the whole directory.
The scripts need `validation.sh`, `security_logging.sh` and the `lib/` directory
next to them: `lib/` holds the Python that parses scheduler output.

### 1. Export Job Data

```bash
# SLURM
./export_with_users.sh 2024-01-01 2024-12-31

# LSF
./export_lsf_comprehensive.sh 2024/01/01 2024/12/31

# PBS/Torque (often needs sudo)
sudo ./export_pbs_comprehensive.sh 20240101 20241231

# UGE/SGE
./export_uge_comprehensive.sh 01/01/2024 12/31/2024

# HTCondor
./export_htcondor_data.sh
```

**Omit dates to export the last year** (one year ago through today). Each scheduler uses its native date format. A malformed date, or a start date after the end date, stops the export before any scheduler command runs.

Each export holds real user names, so the CSV and its `.sha256` checksum are written owner-only (600). If you ran an export with sudo, the files belong to root: `sudo chown "$USER" <file>` before anonymizing it as yourself.

### 2. Export Cluster Configuration

This is a **separate required step** - cluster config is not included in job data export.

```bash
# Run the config export for your scheduler
./export_slurm_cluster_config.sh
./export_lsf_cluster_config.sh
./export_pbs_cluster_config.sh
./export_uge_cluster_config.sh
```

### 3. Anonymize for Sharing (Optional)

```bash
./anonymize_cluster_data.sh input.csv output.csv mapping.txt
# mapping.txt is written owner-only (600). It reverses the anonymization: keep it private
```

> **Security Note:** Scripts include input validation, injection protection, audit logging, and secure file permissions. See [SECURITY.md](SECURITY.md) for details.

---

## What Gets Exported

### Job Data Format

All scripts produce standardized CSV with these columns:

| Column | Description |
|--------|-------------|
| `user` | Username |
| `group` | User's group |
| `account` | Project/accounting identifier |
| `job_id` | Unique job identifier |
| `job_name` | Job name (if available) |
| `cpus_req` | CPUs requested |
| `mem_req` | Memory requested (MB) |
| `mem_used` | Peak memory used (MB) |
| `cpu_time_used` | CPU time consumed (seconds) |
| `walltime_used` | Wall clock time (seconds) |
| `nodes` | Number of nodes |
| `nodelist` | Nodes where job ran |
| `submit_time` | Submission timestamp |
| `start_time` | Start timestamp |
| `end_time` | Completion timestamp |
| `exit_status` | Exit code (0=success) |
| `cpus_alloc` | CPUs actually allocated |
| `partition` | SLURM partition/queue name |
| `qos` | Quality of Service policy |
| `priority` | Job priority value |
| `reservation` | Reservation name (if used) |
| `gpu_count` | Total GPUs allocated |
| `gpu_types` | GPU models with counts (e.g., "v100:2,a100:1") |
| `node_type` | Node category (gpu/highmem/largemem/compute) |

**Blank means not reported.** Every value comes from the scheduler. When the
scheduler reports nothing for a field, the cell is left blank: no exporter fills
in `1`, `unknown` or any other default. Readers that expect a number in every
cell need to handle blanks.

A few columns are derived rather than reported, and say so in their name or
documentation:

| Column | Exporter | Meaning |
|---|---|---|
| `node_type` | SLURM | Classification from GPUs, partition and QoS names |
| `mem_req_basis` | SLURM | What `mem_req` counts: `per_node`, `per_cpu`, `job` (Slurm 21.08 and later report the job total), or blank when the version and suffix don't say |
| `nodes_estimated` | UGE | Node count estimated from slots, assuming 24 cores per node, for parallel jobs whose layout `qacct` can't show. `nodes` is then blank |
| `runaway` | SLURM | See [Runaway jobs](#runaway-jobs) |

**Key Features:**
- **All outcomes captured:** Success, failure, timeout, cancellation, OOM
- **Resource efficiency:** Compare requested vs. used resources
- **GPU tracking:** Automatic detection of GPU count and types (SLURM)
- **Node classification:** Hardware-based detection of node types (SLURM)
- **Scheduler-specific:** Some include `queue`, `status`, `pe_name` columns

### Cluster Configuration Format

| Column | Description |
|--------|-------------|
| `hostname` | Node hostname |
| `cpus` | CPUs per node |
| `memory_mb` | Memory per node (MB) |
| `node_type` | compute, gpu, highmem, etc. |
| `state` | idle, allocated, down, etc. |
| `partition` | Queue/partition name |

---

## Requirements

**No installation needed** - uses standard Unix tools:

- **Bash** 3.2+
- **Python** 3.6+ (standard library only, no pip packages)
- **Scheduler commands:** `sacct`, `bhist`, `qacct`, etc.
- **Permissions:** Read access to scheduler accounting data (may need sudo for PBS)

See [detailed requirements](#detailed-requirements) for scheduler-specific needs.

---

## Usage Guide

### Date Format Quick Reference

| Scheduler | Format | Example |
|-----------|--------|---------|
| SLURM | `YYYY-MM-DD` | `2024-01-31` |
| LSF | `YYYY/MM/DD` | `2024/01/31` |
| PBS/Torque | `YYYYMMDD` | `20240131` |
| UGE/SGE | `MM/DD/YYYY` | `01/31/2024` |
| HTCondor | Days back, 1 to 36500 (default 365) | `90` |

All job exporters: `./export_script [options] [START_DATE] [END_DATE]`
(HTCondor: `[options] [DAYS]`). The options are below.

### Output formats and incremental exports

Every job exporter takes these options, before or after the dates:

| Option | Meaning |
|--------|---------|
| `--format csv\|json\|jsonl` | Output format (default `csv`). `json` is one array of objects; `jsonl` (JSON Lines) is one object per line, best for large exports |
| `--incremental` | Export only what the last incremental run didn't: from the day after it ended through yesterday |
| `--state-file FILE` | Where `--incremental` keeps its place (default `<script>_state.json` in the current directory, such as `export_with_users_state.json`) |
| `--reset` | With `--incremental`: ignore the state file and start over (one year ago, or DAYS back for HTCondor) |

**JSON and JSON Lines** hold the same columns as the CSV, under the same names.
Every value is the CSV text (`"64"`, not `64`), so nothing is converted or
guessed, and a blank cell (not reported) is `null`. The checksum is of the
converted file, and the CSV is removed. Read them with
`pandas.read_json(path, lines=True)` or `spark.read.json(path)` for JSON
Lines. Parquet is not offered: it would need a library outside Python's
standard library, and JSON Lines loads into the same tools.

**Incremental exports** cover whole days and export each job once, in the
run that covers the day it ended:

```bash
# Run daily from cron, in the directory that keeps the exports and the state
cd /data/exports && /opt/sje/export_with_users.sh --incremental --format jsonl
```

- The first run exports one year ago through yesterday (or the dates you
  give) and writes the state file, owner-only (600). Each later run starts
  the day after the last one ended and ends yesterday. A run the same day
  prints "Up to date" and exits 0 without writing anything.
- Dates on the command line override the state; the state then records the
  end date given.
- Each run writes a new output file; with the default name it is dated, so
  daily runs don't overwrite each other. Use one anonymization mapping file
  for all of them, so their IDs match.
- A state file that is unreadable, or that belongs to another scheduler,
  stops the export rather than starting over. Fix or remove it, or run with
  `--reset`.

How each scheduler selects the jobs that ended in the range:

| Scheduler | Selection |
|-----------|-----------|
| SLURM | `sacct --state=BF,CA,CD,DL,F,NF,OOM,PR,TO`: for these states sacct matches the end time. Without `--incremental`, sacct returns jobs in any state during the range (pending and running ones too), as before |
| LSF | `bhist -C`, by completion time, as always |
| PBS | `E` (end) records in the daily accounting files, as always |
| UGE | qacct selects by *start* time, so the window opens `SJE_LOOKBACK_DAYS` (default 31) days early and jobs that didn't end in the range are dropped. A job that ran longer than the lookback is missed: set `SJE_LOOKBACK_DAYS` to your longest allowed run time |
| HTCondor | `CompletionDate`, in seconds: each run takes jobs that completed after the last run started its query, up to the moment it starts its own |

### SLURM

```bash
# Basic export
./export_with_users.sh                        # Last year
./export_with_users.sh 2024-01-01 2024-12-31 # Specific range

# Cluster config
./export_slurm_cluster_config.sh

# Dynamic date ranges
./export_with_users.sh $(date -d '90 days ago' '+%Y-%m-%d') $(date '+%Y-%m-%d')
```

**Output:** `slurm_jobs_with_users_YYYYMMDD.csv` (36 columns), `slurm_cluster_config.csv`

**SLURM-only columns** (at the end of the row, after the standard columns):

| Column | From `sacct` | Meaning |
|---|---|---|
| `eligible_time` | `Eligible` | When the job could first start. Blank if never eligible (for example still held) |
| `walltime_req` | `TimelimitRaw` | Requested time limit in seconds. Blank for `UNLIMITED` or a partition default |
| `gpu_req` | `ReqTRES` | GPUs requested. Set for jobs that never started, unlike `gpu_count` |
| `wait_reason` | `Reason` | Why the job was pending (`Priority`, `Resources`, `JobHeldUser`, ...). Blank for `None` |
| `mem_used_total` | `TRESUsageInTot` | Largest per-step memory total across all tasks (MB) |
| `runaway` | `sacct` vs `squeue` | `yes`, `no` or blank; see [Runaway jobs](#runaway-jobs) |
| `mem_req_basis` | `ReqMem` suffix and Slurm version | `per_node`, `per_cpu`, `job` or blank. `mem_req` is the value without its suffix |
| `gpu_util_max` | `TRESUsageInMax` `gres/gpuutil` | Peak GPU utilization, percent, as Slurm recorded it; see [GPU usage](#gpu-usage) |
| `gpu_mem_max_mb` | `TRESUsageInMax` `gres/gpumem` | Peak GPU memory used (MB); see [GPU usage](#gpu-usage) |

**Memory and CPU time:**

- `sacct` records memory use on the job's steps (`.batch`, `.extern`, `.0`, ...), not
  on the job row. The exporter reads the steps and still writes one row per job.
- `mem_used` is the largest `MaxRSS` of any step: the peak of the **single largest
  task**. For multi-task or multi-node steps it understates total use.
- `mem_used_total` is the largest `TRESUsageInTot` memory of any step: the sum of
  each task's peak. Tasks don't necessarily peak at the same time, so this can
  overstate the true simultaneous peak.
- Both are blank when no step recorded memory (sites without a `jobacct_gather`
  plugin).
- `cpu_time_used` accepts every `TotalCPU` form (`MM:SS.mmm`, `HH:MM:SS`,
  `D-HH:MM:SS`). Values that can't be parsed are left blank and counted in a warning.
- When a step is killed (time limit or `scancel`), `TotalCPU` can miss its child
  processes ([sacct docs](https://slurm.schedmd.com/sacct.html)). A low value on such
  a job is not proof that its cores sat idle.

**Queue wait:** `start_time - eligible_time` excludes time spent held or waiting on a
dependency or begin time. It still includes waits caused by limits that `Eligible`
doesn't track, such as array throttles (`%N`) and per-user or per-account limits.
Check `wait_reason` for those.

#### GPU usage

`gpu_count` says how many GPUs a job held; `gpu_util_max` and `gpu_mem_max_mb`
say whether they did any work. Both are the largest value on any of the job's
steps, from `TRESUsageInMax`: the peak of the busiest task.

- **They need Slurm 23.02 or later** with `gres/gpu` in `AccountingStorageTRES`,
  and a GPU plugin that records usage: `gpu/nvml` (NVIDIA) or `gpu/rsmi` (AMD).
  `gpu/oneapi`, `gpu/generic`, MIG devices and
  `JobAcctGatherParams=DisableGPUAcct` record nothing. Values from before
  23.02.6 are unreliable.
- **Blank means not recorded; 0 means recorded as 0.** An idle GPU, and the
  `.extern` step, often record 0.
- **Multi-GPU steps:** `gpu/nvml` from 24.05.1 sums across the step's GPUs, so
  4 busy GPUs read about 400. From 23.02 to 24.05.0 it counted only one GPU.
  `gpu/rsmi` averages and stays at or under 100. Divide by `gpu_count` for a
  per-GPU figure only when you know the site's plugin and version.
- **It is a peak, not an average** over the job's run. A job that was busy for
  a minute and idle for a day can still show 100.
- Utilization shows that a GPU was doing something, not how well it was used.
  It is good for finding GPUs that sat idle. Detail at the level of compute,
  tensor or memory engines needs DCGM profiling.

#### Runaway jobs

The accounting database sometimes keeps a job `RUNNING` long after it ended, because
it never received the end time. Its `Elapsed` keeps growing, and an analysis would
count cores, memory and GPUs that nobody held. The `runaway` column flags these:

| Value | Meaning |
|---|---|
| `yes` | Accounting says running, but the controller doesn't know the job |
| `no` | Checked, and not a runaway |
| blank | Not checked, or the check couldn't be trusted |

Before running `sacct`, the exporter takes a read-only `squeue` snapshot. It matches
`RUNNING` jobs on raw job ID and submit time, since job IDs can be reused. Only jobs
that started more than 5 minutes before the snapshot are judged. The column is left
blank, and the export says why, when `squeue` fails or when `PrivateData` hides
other users' jobs (unless the exporter runs as root or `SlurmUser`).

Flagged rows are not changed or dropped. `status`, `end_time` and `walltime_used`
stay as Slurm recorded them. Deciding what to do with them is up to the analysis.
The export prints the number of runaway jobs and their core-hours.

To repair the accounting records, an administrator can run
`sacctmgr show runawayjobs`. The exporter never calls it: the command offers to fix
the records it lists, and it needs `AdminLevel` Operator or higher.

**GPU and Advanced Resource Tracking:**

SLURM exports include enhanced resource tracking for modern HPC environments:

- **GPU Detection:** Automatically extracts GPU count and types from TRES allocation
  - Example: `gpu_count=4`, `gpu_types="v100:2,a100:2"`
  - Supports heterogeneous GPU jobs (multiple GPU types)
  - Empty for non-GPU jobs (not "0" or "none")

- **Node Type Classification:** Multi-tier detection based on:
  1. Hardware presence (GPU count > 0 → "gpu")
  2. Partition name patterns (highmem, largemem, gpu)
  3. QoS policy hints (gpu-qos, highmem-qos)
  4. Default fallback ("compute")

- **Scheduling Information:** Partition, QoS, priority, and reservation data for advanced analysis

**Example Output for GPU Job:**
```csv
user,group,account,job_id,...,gpu_count,gpu_types,node_type
alice,research,proj123,12345,...,4,"v100:4",gpu
bob,physics,proj456,12346,...,2,"a100:2",gpu
charlie,chem,proj789,12347,...,"","",compute
```

This enables accurate Service Unit (SU) calculations where GPUs represent 50%+ of resource value.

### LSF

```bash
# Basic export
./export_lsf_comprehensive.sh                 # Last year
./export_lsf_comprehensive.sh 2024/01/01 2024/12/31

# Cluster config
./export_lsf_cluster_config.sh

# Background execution for large exports
nohup ./export_lsf_comprehensive.sh 2024/01/01 2024/12/31 &
```

The exporters read every user's jobs (`bhist -u all`) from every event log
file (`-n 0`, up to LSF's limit of 100 files); without `-n`, bhist reads only
the current `lsb.events`. `bacct -C` reads `lsb.acct` and its archived files.
If `-u all` is refused, the export continues with your own jobs, says so, and
logs a warning.

The columns come from `bhist -l`'s job header (user, project, user group), its
events (submission, dispatch, the end and its exit code, CPU time), `MAX MEM`,
and the `RUN` time in its time summary. `bacct -l` fills in what bhist left
blank and adds jobs whose events have rotated out of `lsb.events`. The
exporters set `LSB_DISPLAY_YEAR=Y` so times carry a year; if your LSF ignores
it, the year is worked out from the weekday and the end of the date range.
`mem_req` is the `rusage[mem=...]` value as written, in your site's
`LSF_UNIT_FOR_LIMITS` when it has no unit.

**Output:** `lsf_jobs_with_users_YYYYMMDD.csv` (22 columns), `lsf_cluster_config.csv`

**Scheduling and Priority Tracking:**
- Now includes `qos` (Quality of Service from Project Name or Service Class)
- Now includes `priority` (job priority value)
- Priority-based accounting for fair share analysis
- QoS-specific weight factors for SU calculations

### PBS/Torque

```bash
# Basic export (usually needs sudo)
sudo ./export_pbs_comprehensive.sh            # Last year
sudo ./export_pbs_comprehensive.sh 20240101 20241231

# Cluster config
./export_pbs_cluster_config.sh

# Verbose mode for debugging
VERBOSE=1 sudo ./export_pbs_comprehensive.sh 20240101 20241231

# Accounting logs somewhere else
sudo PBS_ACCT_DIR=/path/to/accounting ./export_pbs_comprehensive.sh
```

The exporter reads one accounting file per day in the range, named `YYYYMMDD`. Compressed days (`YYYYMMDD.gz`, `YYYYMMDD.bz2`) are read too; if a day exists both plain and compressed, only the plain file is read. Without `PBS_ACCT_DIR` it looks in `$PBS_HOME/server_priv/accounting`, then the usual `/var/spool` locations.

**Output:** `pbs_jobs_with_users_YYYYMMDD.csv` (18 columns), `pbs_cluster_config.csv`

**Enhanced Resource Tracking:**
- Now includes `mem_used`, `cpu_time_used`, `walltime_used`, `cpus_alloc`
- Compare requested vs. actual resource usage
- Accurate Service Unit calculations based on actual consumption

### UGE/SGE

```bash
# Basic export
./export_uge_comprehensive.sh                 # Last year
./export_uge_comprehensive.sh 01/01/2024 12/31/2024

# Cluster config
./export_uge_cluster_config.sh

# Check what qacct has for a day (qacct's own time format: CCYYMMDDhhmm)
qacct -b 202001010000 -e 202001012359 -j | head
```

The exporters take `MM/DD/YYYY` and convert it to qacct's `CCYYMMDDhhmm`,
covering the whole of both days. qacct selects jobs by **start** time, so a job
that started before the range and ended inside it isn't exported.

**Output:** `uge_jobs_with_users_YYYYMMDD.csv` (22 columns), `uge_cluster_config.csv`

**Enhanced Scheduling Tracking:**
- Now includes `priority` (job priority value from qacct)
- Now includes `cpus_alloc` (actual CPUs allocated, same as slots)
- Priority-based fair share analysis
- Accurate CPU allocation tracking

**Note:** UGE captures parallel environment (PE) jobs with `pe_name` and `slots` columns.

**Node counts:** `nodes` is set only when it is known: `1` for jobs without a PE or
with an SMP PE, or computed from a fixed `allocation_rule`. For `$fill_up`,
`$round_robin` or an unknown PE, `qacct` doesn't show how the slots were placed, so
`nodes` is blank and `nodes_estimated` holds an estimate that assumes 24 cores per
node.

**Memory used:** `mem_used` is in MB, from `maxvmem` (peak virtual memory), or from
`ru_maxrss` (peak resident set size) when `maxvmem` wasn't sampled. Both exporters
read every way `qacct` prints these: `2.479G` (SGE, OGS, Univa and Altair Grid
Engine), `2.479GB` (Son of Grid Engine), and plain numbers, which are bytes for
`maxvmem` and KB for `ru_maxrss`. A value of `0` means it wasn't collected, so
`mem_used` is blank. Virtual memory can be much larger than the resident memory that
SLURM's `MaxRSS` reports, especially for GPU and Java jobs.

### HTCondor

```bash
# Jobs completed in the last 365 days (the default)
./export_htcondor_data.sh

# Or another number of days, a whole number from 1 to 36500
./export_htcondor_data.sh 90
```

**Output:** `htcondor_jobs_with_users_YYYYMMDD.csv` (19 columns)

**Job Lifecycle Tracking:**
- Now includes `status` (IDLE, RUNNING, COMPLETED, HELD, etc.)
- Now includes `priority` (job priority value)
- Job status mapping from HTCondor codes to human-readable strings
- Priority-based scheduling analysis

**Note:** HTCondor architecture differs from traditional schedulers (no queues/partitions/reservations).

### Auto-Detection

Don't know your scheduler?

```bash
./export_cluster_configs_all.sh
```

Automatically detects your scheduler and runs the appropriate export.

---

## Anonymization

Replaces identifying values with stable anonymous IDs so the data can be shared.

### Usage

```bash
./anonymize_cluster_data.sh [--job-names drop|hash|keep] [--yes] input.csv output.csv mapping.txt
```

The mapping file is written with permissions 600. If it already exists, its IDs
are reused and new names are added to it.

The input and output can each be CSV, JSON or JSON Lines, by their extension
(`.csv`, `.json`, `.jsonl`), so an export made with `--format jsonl` can be
anonymized as it is, or converted on the way.

### What is anonymized

Columns are matched by header name (case-insensitive):

| Columns | Output |
|---|---|
| `user`, `uid`, `username` | `user_0001`, `user_0002`, ... |
| `group`, `gid`, `groupname` | `group_0001`, ... |
| `account` | `account_0001`, ... |
| `partition`, `queue`, `qos`, `reservation` | `partition_0001`, `queue_0001`, `qos_0001`, `reservation_0001`; comma-separated lists are mapped element by element. The `*` that `sinfo` adds to the default partition is kept (`compute*` becomes `partition_0001*`), so it gets the same ID as in job files |
| `pe_name` (UGE parallel environment) | `pe_0001`, ... |
| `hostname`, `nodename`, `nodelist`, `host`, `node`, `exec_host` | `node_0001`, ...; host lists such as `node[001-004,007]` are expanded and each host is mapped. PBS `/0*4` suffixes and `+` separators are kept. `None assigned` is kept |
| `job_name`, `jobname` | blank by default. `--job-names hash` writes a keyed per-user hash (`job_<hex>`), so repeated runs of one job can still be linked. `--job-names keep` passes names through unchanged |

Columns that hold only times, counts, states or hardware descriptions (for
example `job_id`, `cpus_req`, `submit_time`, `status`, `gpu_types`) pass through.
**Any other column also passes through unchanged and is reported as unreviewed.**
The script prints how it handled every column, and says the output can be shared
only when no column was passed through unreviewed.

### Example

**Before:**
```csv
user,group,account,partition,nodelist,cpus_req
alice,alice,pi_smith_chem,smith_gpu,"node[001-002]",16
bob,bob,pi_jones,general,node001,32
```

**After:**
```csv
user,group,account,partition,nodelist,cpus_req
user_0001,group_0001,account_0002,partition_0002,"node_0001,node_0002",16
user_0002,group_0002,account_0001,partition_0001,node_0001,32
```

### Stable IDs across files

New names get the next free number, in sorted order, so IDs never depend on row
order (with `--project-pattern` they are numbered in random order instead; see
below). To join anonymized files (jobs and cluster config, or several export
periods), **pass the same mapping file to every run**. Its IDs are reused, so the
same user, account or host gets the same ID in every file.

The mapping file is JSON. Mapping files from version 1.2 and earlier are plain
text and can't be reused: the script refuses them rather than overwrite them.

**⚠️ Keep the mapping file private!** It reverses the anonymization, and it
holds the key used by `--job-names hash`.

### Linking accounts to projects

Some sites give one project several accounts and put the project number in the
account name, such as `proj123_general` and `proj123_cds`. Each account gets
its own ID, which hides that they belong together. `--project-pattern` adds a
`project` column at the end that links them:

```bash
./anonymize_cluster_data.sh --project-pattern 'proj([0-9]+)' jobs.csv jobs_anon.csv mapping.txt
```

```csv
user,group,account,partition,job_id,project
user_0001,group_0001,account_0002,partition_0001,1001,project_0001
user_0002,group_0001,account_0001,partition_0001,1002,project_0001
user_0003,group_0002,account_0003,partition_0002,1003,project_0002
user_0004,group_0003,account_0004,partition_0001,1004,
```

- The pattern is searched for in each real account name. It needs exactly one
  capture group, which holds the project number.
- Accounts that don't match get a blank `project`. The script reports how many
  accounts didn't match, never which.
- Project IDs are stored in the mapping file, so they stay the same across
  files and export periods. Use the same pattern on every run that shares a
  mapping file.
- With `--project-pattern`, every new ID (project, account, group, user and so
  on) is numbered in random order rather than sorted order. In sorted order,
  the first account or group ID of each project would follow the order of the
  real project numbers wherever a name holds one. IDs already in a reused
  mapping file keep their numbers; start a new mapping file to get random
  numbering throughout.
- Real account names and project numbers are written only to the mapping file.
  The pattern isn't printed or logged, since it can describe a site's naming
  scheme.
- The script stops before writing anything if the pattern is invalid or has
  more or fewer than one capture group, if the input has no `account` column,
  or if it already has a `project` column.

Without `--project-pattern`, the output is the same as before.

### Complete Workflow

```bash
# 1. Export data
./export_with_users.sh 2024-01-01 2024-12-31
./export_slurm_cluster_config.sh

# 2. Anonymize both files with one mapping file, so their IDs match
./anonymize_cluster_data.sh slurm_jobs_with_users_20260212.csv jobs_anon.csv mapping.txt
./anonymize_cluster_data.sh slurm_cluster_config.csv config_anon.csv mapping.txt

# 3. Share anonymized files (NOT the mapping!)
scp jobs_anon.csv config_anon.csv remote:~/data/

# 4. Encrypt the mapping when not in use
gpg --encrypt --recipient you@example.com mapping.txt
```

If the data check finds unexpected characters in a user, group or host column,
the script asks before continuing. In non-interactive runs it stops instead;
pass `--yes` to continue anyway.

---

## Service Units

`su_report.sh` adds service units (SUs) to any job export, CSV, JSON or JSON
Lines, anonymized or not, and summarizes them:

```bash
./su_report.sh slurm_jobs_with_users_20240131.csv                 # SU = core-hours
./su_report.sh --config su.ini --by user,account --period month jobs.csv jobs
```

It writes `<prefix>_su.<ext>`, the jobs with these columns added:

| Column | Meaning |
|--------|---------|
| `core_hours` | CPUs x `walltime_used` hours. CPUs are the first of `cpus_alloc`, `cpus_req`, `cpus` and `slots` the job has |
| `cpu_hours` | `cpu_time_used` in hours |
| `gpu_hours` | GPUs (`gpu_count`, else `gpu_req`) x walltime hours. 0 for a job without GPUs when the export reports GPUs; blank when it doesn't |
| `mem_gb_hours` | `mem_used` in GB x walltime hours. `mem_used` is the peak the scheduler reports (per task on SLURM), not the memory allocated |
| `su_weight` | The weight for the job's partition, queue or node type |
| `su` | The model's value x `su_weight` |

and one summary per `--by` column, `<prefix>_su_by_<column>.csv`, with each
value's jobs, total hours, total SU and SU per job, largest first. The
default is user, account, and partition or queue. `--period day|week|month`
splits each summary by when jobs ended.

A value the export lacks leaves the columns that need it blank; the report
says how many jobs have no SU, and they count as no hours in the summaries.
The basic exporters (`export_lsf_data.sh`, `export_pbs_data.sh`,
`export_uge_data.sh`) have no `walltime_used`, so use the comprehensive ones.

**Models and weights** come from an INI file; [`su.example.ini`](su.example.ini)
documents every setting:

| `[model] type` | SU before the weight |
|----------------|----------------------|
| `core_hours` (default) | CPUs x walltime hours |
| `cpu_hours` | CPU time used, in hours |
| `normalized` | `cpu_factor` x core_hours + `memory_factor` x mem_gb_hours + `gpu_factor` x gpu_hours |
| `custom` | `[custom] formula`, such as `max(core_hours, cpu_hours) + 4 * gpu_hours` |

A custom formula is arithmetic only (numbers, `+ - * / // %`, parentheses,
`min`, `max`, `abs` and the variables listed in the example). It is parsed and
checked, never run as code, and anything else is refused. Weights are matched
against the partition, queue and node type names, in any case; on anonymized
data, use the anonymized names (`partition_0001`).

The outputs are owner-only (600), with checksums. The summaries have user
and account names: anonymize them with the job export's mapping file, so
their IDs match, or run the report on the anonymized export.

---

## Testing and Quality Assurance

### Run All Checks

```bash
./run_checks.sh  # Runs tests + linting
```

### Test Harness

```bash
./test_exports.sh
```

Validates:
- Python/Bash version compatibility
- Script executability
- Python syntax in `lib/`
- Anonymization functionality
- File permissions security
- Documentation completeness

### Security Fuzzing

```bash
./security_tests.sh
```

Tests protection against:
- Command injection (7 tests)
- Path traversal (3 tests)
- Input length attacks (2 tests)
- Special characters (5 tests)

### Python Linting

```bash
pip install ruff  # Optional but recommended
./lint_python.sh
```

### Security Scanning

**Bandit (Python Security Scanner):**
```bash
pip install bandit  # or: pipx install bandit
./run_bandit.sh
```

**ShellCheck (Bash Security Linter):**
```bash
# macOS
brew install shellcheck

# Ubuntu/Debian
apt-get install shellcheck

./run_shellcheck.sh
```

**Automated CI/CD:**
All security checks run automatically on every push and pull request via GitHub Actions. See `.github/workflows/security.yml`.

> **Note:** Snyk vulnerability scanning requires a `SNYK_TOKEN` secret. See [SECURITY_SETUP.md](SECURITY_SETUP.md) for setup instructions.

See [TESTING.md](TESTING.md) for complete testing documentation.

---

## Security

This project implements comprehensive security measures with automated scanning and validation.

### Security Features

**Input Validation:**
- Command injection protection (18 attack patterns tested)
- Path traversal prevention
- Input length validation
- Special character sanitization

**Automated Security Scanning:**
- **Bandit**: Python security scanner (AST-based static analysis)
- **ShellCheck**: Bash security linter (best practices and vulnerabilities)
- **Snyk**: Dependency vulnerability scanning
- **Security fuzzing**: 23 security tests (injection, module hijacking, output permissions), all passing

**Data Protection:**
- Secure file permissions (600) on sensitive files
- SHA256 checksums for data integrity
- Anonymization with cryptographic mapping
- Security audit logging

### Security Status

All security checks run automatically on every commit via GitHub Actions:

[![Security Checks](https://github.com/scttfrdmn/scheduler-job-export/actions/workflows/security.yml/badge.svg)](https://github.com/scttfrdmn/scheduler-job-export/actions/workflows/security.yml)
[![Test Matrix](https://github.com/scttfrdmn/scheduler-job-export/actions/workflows/tests.yml/badge.svg)](https://github.com/scttfrdmn/scheduler-job-export/actions/workflows/tests.yml)
[![Known Vulnerabilities](https://snyk.io/test/github/scttfrdmn/scheduler-job-export/badge.svg)](https://snyk.io/test/github/scttfrdmn/scheduler-job-export)

**Current Results:**
- ✅ Bandit: 0 security issues (174 lines scanned)
- ✅ ShellCheck: 0 critical errors
- ✅ Security fuzzing: 23/23 tests passing
- ✅ Input validation: All injection attempts blocked

### Security Documentation

- **[SECURITY.md](SECURITY.md)** - Security policy and vulnerability reporting
- **[SECURITY_SETUP.md](SECURITY_SETUP.md)** - Security tool setup and configuration
- **[TESTING.md](TESTING.md)** - Detailed testing documentation including security tests

### Reporting Security Issues

If you discover a security vulnerability, please follow our [security policy](SECURITY.md) for responsible disclosure.

---

## Troubleshooting

### Command Not Found

```bash
# SLURM
module load slurm
which sacct

# LSF
source /path/to/lsf/conf/profile.lsf

# UGE
source /path/to/sge/default/common/settings.sh
```

### Permission Denied

```bash
# PBS usually needs sudo
sudo ./export_pbs_comprehensive.sh 20240101 20241231

# LSF: the exporters run bhist -u all. If your site hides other users' jobs
# (SECURE_JOB_INFO_LEVEL in lsb.params), run them as an LSF administrator;
# otherwise the export warns that it holds only your own jobs
```

### Export Too Slow

```bash
# Use shorter date ranges
./export_lsf_comprehensive.sh 2024/10/01 2024/10/31

# Or run in background
nohup ./export_lsf_comprehensive.sh 2024/01/01 2024/12/31 &
```

### Encoding Issues

```bash
export LC_ALL=en_US.UTF-8
./export_with_users.sh
```

### Verbose and Debug Modes

All export scripts support two environment variable flags that help diagnose
field-mapping problems without modifying any files.

#### Field Coverage Summary (always on)

Every script prints a field coverage table to stderr after parsing, showing
what percentage of records have each column populated:

```
Field coverage (47 records):
  user                       100%
  group                      100%
  submit_time                100%
  mem_used                     0% ← empty
  cpu_time_used               42% ← partial
  ...
```

Columns marked `← empty` mean the field was never populated — likely a
scheduler version mismatch (e.g. an LSF whose `bhist -l` prints no `MAX MEM` line).
Columns marked `← partial` were populated for some records but not others.

#### VERBOSE=1 — Raw Scheduler Output

Prints the first lines of raw scheduler command output to stderr before
parsing, so you can see exactly what the command returned on that machine:

```bash
VERBOSE=1 ./export_with_users.sh 2024-01-01 2024-12-31
VERBOSE=1 ./export_lsf_comprehensive.sh 2024/01/01 2024/12/31
VERBOSE=1 ./export_pbs_comprehensive.sh 20240101 20241231
VERBOSE=1 ./export_uge_comprehensive.sh 01/01/2024 12/31/2024
VERBOSE=1 ./export_htcondor_data.sh 365
```

Example output:

```
================================================================
VERBOSE: Raw bhist output (first 20 lines):
Job <1001>, Job Name <train>, User <alice>, ...
Mon Jan 15 08:00:00 2024: Submitted from host <login01>...
  ... (12847 total lines)
================================================================
```

This immediately shows whether the scheduler command is returning data
at all, and what format the field names are in — critical for diagnosing
LSF/UGE version mismatches.

#### DEBUG=1 — Per-Record Field Trace

Prints a line for every parsed record showing how many fields were populated
and which ones are empty:

```bash
DEBUG=1 ./export_lsf_comprehensive.sh 2024/01/01 2024/12/31 2>&1 | head -40
```

Example output:

```
DEBUG [lsf] job 1001: 18/22 fields populated
  Empty: mem_used, cpu_time_used, walltime_used, qos
DEBUG [lsf] job 1002: 15/22 fields populated
  Empty: mem_used, cpu_time_used, walltime_used, qos, start_time, end_time, exit_status
```

Empty `start_time`/`end_time` on every record means the date field names
don't match your LSF version — combine with `VERBOSE=1` to see the actual
field names in the raw output.

#### Combining modes

```bash
# Most informative for diagnosing a new site
VERBOSE=1 DEBUG=1 ./export_lsf_comprehensive.sh 2024/01/01 2024/01/02 2>&1 | tee debug.log
```

Both flags can be used together. The output goes to stderr so it doesn't
contaminate the CSV. Redirect with `2>&1 | tee debug.log` to capture it.

---

## Advanced Topics

### Scheduler-Specific Details

<details>
<summary><b>SLURM</b></summary>

**Advantages:**
- Fast exports with `sacct`
- Comprehensive data
- Usually no special permissions needed

**Limitations:**
- Limited retention period (often 30-90 days)
- May need slurmdbd for older data

**Tips:**
```bash
# Check retention period
sacct --starttime=2020-01-01 --endtime=2020-01-02 -X

# Export specific partition
sacct -r partition_name ...
```

</details>

<details>
<summary><b>LSF</b></summary>

**Advantages:**
- Rich history via `bhist`
- Good backwards compatibility

**Limitations:**
- Seeing other users' jobs may need an LSF administrator, depending on `SECURE_JOB_INFO_LEVEL`
- Can be slow on large datasets

**Tips:**
```bash
# Test on small range first
bhist -C 2024/12/01,2024/12/01 -l -u all -n 0 | head

# Background for large exports
nohup ./export_lsf_comprehensive.sh 2024/01/01 2024/12/31 &
```

</details>

<details>
<summary><b>PBS/Torque</b></summary>

**Advantages:**
- Detailed accounting logs
- Long retention (often years)

**Limitations:**
- Usually requires sudo
- Log format varies by version

**Tips:**
```bash
# Check log location
ls -lh /var/spool/pbs/server_priv/accounting/

# Copy logs (one-time sudo)
sudo cp -r /var/spool/pbs/server_priv/accounting/ ~/pbs_logs/
```

</details>

<details>
<summary><b>UGE/SGE</b></summary>

**Advantages:**
- Structured `qacct` output
- Usually no special permissions
- Captures parallel environment (PE) jobs

**Limitations:**
- US date format (MM/DD/YYYY)
- May have data gaps
- Multi-node PE jobs show limited hostname info

**Parallel Environment Handling:**
- Queries PE configs via `qconf -sp`
- Calculates accurate node counts from allocation rules
- Captures PE name and slots in output

**Tips:**
```bash
# List parallel environments
qconf -spl

# View PE configuration
qconf -sp mpi

# Check what qacct has for a day
qacct -b 202001010000 -e 202001012359 -j | head
```

</details>

<details>
<summary><b>HTCondor</b></summary>

**Advantages:**
- Powerful query language
- Usually complete history

**Limitations:**
- Complex output format
- May need multiple queries

**Tips:**
```bash
# Check history size
condor_history -limit 10

# Time-based constraint
condor_history -constraint 'JobStartDate >= 1704067200'
```

</details>

### Expected File Sizes

| Jobs | CSV Size (uncompressed) |
|------|-------------------------|
| 10,000 | ~2 MB |
| 100,000 | ~20 MB |
| 1,000,000 | ~200 MB |
| 10,000,000 | ~2 GB |

**Tip:** Compress large files: `gzip jobs_export.csv` (typically 10-20% of original)

### Data Format Standardization

Normalize exports from multiple schedulers:

```bash
python3 standardize_cluster_config.py input_config.csv
# Output: input_config_standardized.csv
```

Converts all scheduler formats to common structure for cross-scheduler analysis.

---

## Reference

### Detailed Requirements

**All Schedulers:**
- Bash 3.2+ (tested on macOS, Linux, BSD)
- Python 3.6+ (standard library only: csv, sys, datetime, collections, re, os)
- Date command (GNU or BSD, auto-detected)
- Common Unix tools: wc, head, tail, grep, cut, sort, mktemp

**Scheduler-Specific:**
- **SLURM:** `sacct`, `sinfo`
- **LSF:** `bhist`, `bacct`, `bhosts` (seeing every user's jobs may need an LSF administrator)
- **PBS/Torque:** `/var/spool/pbs/server_priv/accounting/`, `pbsnodes` (often needs sudo)
- **UGE/SGE:** `qacct`, `qhost`, `qconf`
- **HTCondor:** `condor_history`, `condor_status`

### Output File Locations

Scripts create timestamped files in current directory:

```
slurm_jobs_with_users_YYYYMMDD.csv       # SLURM job data
slurm_cluster_config.csv                 # SLURM cluster config
lsf_jobs_with_users_YYYYMMDD.csv        # LSF job data
lsf_cluster_config.csv                   # LSF cluster config
pbs_jobs_with_users_YYYYMMDD.csv         # PBS job data
pbs_cluster_config.csv                   # PBS cluster config
uge_jobs_with_users_YYYYMMDD.csv         # UGE job data
uge_cluster_config.csv                   # UGE cluster config
htcondor_jobs_with_users_YYYYMMDD.csv    # HTCondor job data
htcondor_cluster_config.csv              # HTCondor cluster config
```

### Security & Privacy Considerations

**Job data may contain:**
- Usernames and group memberships
- Job submission patterns
- Resource usage patterns

**Recommendations:**
1. Anonymize before sharing outside your organization
2. Encrypt during transfer (scp, sftp, encrypted email)
3. Secure storage with restricted access
4. Get institutional approval before collecting
5. Delete mapping files if not needed long-term

See [SECURITY.md](SECURITY.md) for comprehensive security documentation.

---

## Contributing

Contributions are welcome! See [open issues](https://github.com/scttfrdmn/scheduler-job-export/issues) for enhancement opportunities.

**Areas for enhancement:**
- Additional scheduler support
- Better error handling
- Performance optimizations
- Additional output formats (JSON, Parquet)

**Before contributing:**
1. Check [existing issues](https://github.com/scttfrdmn/scheduler-job-export/issues) or create a new one
2. Run `./run_checks.sh` to ensure tests pass
3. Test with real scheduler data when possible
4. Update documentation as needed
5. Reference issue numbers in commits: `Fix #123: description`

See [PROJECT_MANAGEMENT.md](PROJECT_MANAGEMENT.md) for workflow details, labels, and milestones.

---

## Support

**For issues or questions:**
1. Check the [troubleshooting section](#troubleshooting)
2. Review your scheduler's documentation
3. Test with a small date range first
4. Check file permissions and command availability

**What's NOT included:**
This is a data collection toolkit. It does NOT include:
- Analysis scripts
- Visualization tools
- Statistical analysis
- Machine learning models
- Cloud migration calculators

Export raw data, then analyze with your preferred tools (Python, R, Excel, etc.).

---

## License

Apache License 2.0 - See [LICENSE](LICENSE) file for details.

Copyright 2026 Scott Friedman

---

## Versioning

This project adheres to [Semantic Versioning 2.0.0](https://semver.org/spec/v2.0.0.html) and maintains a changelog following [Keep a Changelog 1.0.0](https://keepachangelog.com/en/1.0.0/).

- **MAJOR** version for incompatible API changes
- **MINOR** version for new functionality (backward compatible)
- **PATCH** version for bug fixes (backward compatible)

See [CHANGELOG.md](CHANGELOG.md) for detailed release notes and [Releases](https://github.com/scttfrdmn/scheduler-job-export/releases) for all versions.

**Current Version:** [v1.0.0](https://github.com/scttfrdmn/scheduler-job-export/releases/tag/v1.0.0)

---
