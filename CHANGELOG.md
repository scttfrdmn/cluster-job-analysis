# Changelog

All notable changes to this project will be documented in this file.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.0.0/),
and this project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## [Unreleased]

## [1.7.0] - 2026-12-15

### Added
- **SLURM GPU usage**: `gpu_util_max` (percent) and `gpu_mem_max_mb`, the
  largest `gres/gpuutil` and `gres/gpumem` on any of the job's steps, from
  `TRESUsageInMax`. Blank when Slurm recorded nothing, 0 when it recorded 0.
  The README explains the version, plugin and multi-GPU caveats (#24).
- **Benchmarks** (`tests/bench/`): `bench.py` times every scheduler's main
  exporter, the JSON Lines conversion, the anonymizer and `su_report.sh` on
  generated jobs in each scheduler's real format, and measures their peak
  memory. `--check` fails on the targets in #3 (100K jobs exported in 2
  minutes and anonymized in 30 seconds, every step under 500 MB) and on a
  row count that doesn't match the jobs. CI runs it at 100K jobs. The
  numbers are in TESTING.md (#3).

### Changed
- **LSF, PBS, UGE and HTCondor exporters** write each job as they read it,
  as the SLURM exporter does, instead of holding every job in memory. At 1M
  jobs they used 1.4 to 3.2 GB; PBS, UGE and HTCondor now stay under 20 MB.
  The LSF exporter keeps bacct's records in a temporary SQLite file while it
  merges them (owner-only, removed at the end) and stays under 100 MB.
  Output is unchanged (#3).
- **ShellCheck is enforced**: every shell script, the bats helpers and the
  Docker mocks pass `shellcheck -x` with all optional checks on, and CI now
  fails on any finding. `.shellcheckrc` gives the reason for each check it
  disables. Fixes along the way: `grep -q` at the end of a pipe (a race under
  `pipefail`), permission checks that parsed `ls -l`, and `local x=$(cmd)`
  hiding a failure (#7).

## [1.6.0] - 2026-12-15

### Added
- **Output formats**: every job exporter takes `--format csv|json|jsonl`.
  JSON is one array of objects and JSON Lines one object per line, with the
  CSV's column names; values stay text and a blank cell is `null`. The
  checksum is of the converted file. Parquet is not offered, to keep to the
  standard library; JSON Lines loads into pandas and Spark (#9).
- **Incremental exports**: `--incremental` exports from the day after the
  last incremental run through yesterday, and records where it got to in an
  owner-only state file (`--state-file`, default `<script>_state.json`).
  `--reset` starts over. Each job is exported once, by the run that covers
  the day it ended: SLURM asks sacct for ended jobs only, and UGE looks back
  `SJE_LOOKBACK_DAYS` (default 31) days, since qacct selects by start time,
  and keeps the jobs that ended in the range. HTCondor works in seconds from
  the last run. An unreadable state file, or one from another scheduler,
  stops the export (#10).
- **Service units** (`su_report.sh`): adds `core_hours`, `cpu_hours`,
  `gpu_hours`, `mem_gb_hours`, `su_weight` and `su` to any job export, and
  writes summaries by user, account, partition or queue, optionally per day,
  week or month. Models: core-hours (default), CPU-hours, normalized
  (CPU, memory and GPU factors) and a custom arithmetic formula, which is
  parsed and checked, never run as code. Weights by partition, queue or node
  type come from an INI file (`su.example.ini`). The anonymizer passes the
  SU columns through (#11).
- **Anonymizer**: reads and writes CSV, JSON and JSON Lines, by each file's
  extension, so it can also convert between them. The record count it logs
  now comes from the rows written, not from counting lines.

### Fixed
- **SLURM**: the end date was left out of every export. sacct reads a bare
  date as midnight at its start, so `2024-01-01 2024-12-31` stopped at the
  start of December 31, and a one-day range covered only midnight. The end is
  now the day's last second (#67).

## [1.5.0] - 2026-12-15

### Added
- **Test coverage**: `./run_coverage.sh` measures the Python in `lib/sjexport/`
  across the unit and bats tests (96% now; it fails below 90%), with
  `--html` for a report. With kcov installed, `KCOV=1` also measures the shell
  scripts. CI runs both and uploads the reports as artifacts; see TESTING.md
  (#4).
- **Docker test environment** (`tests/docker/`, `docker-compose.yml`): Rocky
  Linux 8 (bash 4.4, Python 3.6) with mock commands for every scheduler that
  print the test fixtures. `docker compose run --rm tests` runs every suite;
  `docker compose run --rm <scheduler>` runs that scheduler's exporters end to
  end (`tests/docker/smoke.sh`), then anonymizes the output. It replaces
  `tests/Dockerfile.rhel8` (#5).
- **CI test matrix** (`.github/workflows/tests.yml`): the unit tests on Python
  3.6 to 3.13, one end-to-end job per scheduler in the Docker environment, and
  every suite on Rocky Linux 8. The README badge shows its result instead of a
  fixed "passing" (#6).
- **Python unit tests** in `tests/unit/`, using the standard library's
  `unittest` (pytest also runs them), with `./run_unit_tests.sh`. They cover
  every job parser (SLURM, LSF, PBS, UGE, HTCondor), the anonymizer (column
  rules, host lists, IDs, mapping file, project pattern), and the shared
  helpers. The parsing that sat in each module's `__main__` block is now in
  functions; output is byte-identical. They run in CI and in `run_checks.sh`,
  which now also runs `security_tests.sh` (#1).

### Changed
- **All scripts**: the Python that parses scheduler output and anonymizes data
  moved out of heredocs into `lib/sjexport/`, one module per step, run through
  `lib/sje.py`. **Scripts now need the `lib/` directory next to them**, as they
  already needed `validation.sh` and `security_logging.sh`. Output is unchanged.
  The duplicated helpers (`debug_record`, `field_coverage_summary`,
  `qacct_mem_mb`) are now single shared copies (#8).
- **All job exporters** share their date handling, closing step and next-steps
  text through `lib/common.sh`, which now also loads `validation.sh` and
  `security_logging.sh` (#8):
  - The `*_data.sh` exporters now validate their dates like the comprehensive
    ones. Every exporter rejects a start date after the end date.
  - The default range is one year ago through today everywhere. The UGE
    exporters started at a fixed `01/01/2024` (`export_uge_data.sh`) or on
    January 1 of last year (`export_uge_comprehensive.sh`).
  - Every exporter, not only SLURM, writes a SHA256 checksum and logs its
    start and record count. The summary line reads
    `Export complete: N records in <file>`.
  - Next steps name the anonymizer with a mapping file, and no longer point to
    `analyze_*.py` and `analyze_cluster_config.sh` scripts that don't exist.

### Fixed
- **UGE**: `export_uge_comprehensive.sh` stopped, with no message, on a
  parallel environment whose `qconf -sp` has no `allocation_rule` line: under
  `pipefail` the `grep` failed. Its variant detection no longer pipes into
  `grep -q`, which can fail at random under `pipefail` (SC2337).
- **Tests**: a bats test used `shasum`, which RHEL 8 doesn't install by
  default.
- **SLURM and PBS: the cluster config exporters wrote broken or made-up
  values** (#62).
  - `export_slurm_cluster_config.sh` split sinfo's fields on commas, but GRES
    holds commas when a node has several (`gpu:a100:4,shard:8`), so those rows
    gained columns and Partition and State moved. The CSV is now written by
    `lib/sjexport/slurm_config.py`, also for `export_cluster_configs_all.sh`.
    A node in several partitions was counted only in the last one. A failed
    sinfo now stops the export.
  - `export_pbs_cluster_config.sh` wrote `1` for a missing CPU count, `0` for
    missing memory and `unknown` for a missing state (#25). It never read
    Torque's memory, which is in the `status` line (`physmem`). PBS Pro sizes
    without a unit were taken as kb (they are bytes), and decimals and `tb`
    were not read. pbsnodes error messages became nodes in the CSV. The
    summary could crash on a GPU count that wasn't a number.
- **HTCondor: `account` and `group` were blank for jobs with only
  `AcctGroup`.** condor_history prints `undefined` for a missing
  `AccountingGroup`, which stopped the fallback to `AcctGroup`. `group` is now
  `AcctGroup` (subgroups included, such as `group_physics.theory`), else
  `AccountingGroup` without its user part; it used to keep only the part
  before the first dot. `cpu_time_used` of a restarted job with no system CPU
  time counted only its last run. Lines whose first or last value is empty
  were dropped (#57).
- **LSF: the job exporters didn't read real `bhist -l` output.** They looked
  for `Key: value` lines (`Submitted Time:`, `Exit Code:`, `Execution Hosts:`)
  that bhist doesn't print, so on a cluster only `job_id`, `user`, `job_name`
  and `mem_used` were filled. They now read what bhist prints: the job header,
  the timed events (submission with its tasks, queue and `rusage[mem=...]`;
  dispatch with its hosts; the end with its exit code and CPU time),
  `MAX MEM`, and the `RUN` column of the time summary for `walltime_used`.
  Lines wrapped at 80 columns are joined, and times without a year (bhist's
  default) get one from the weekday and the end of the date range; the
  exporters also set `LSB_DISPLAY_YEAR=Y`. Also fixed (#56):
  - Jobs whose name contains `SUMMARY` were dropped, and so were array
    elements (`Job <1004[2]>`).
  - `bacct -l` output was fetched and ignored. It now fills in what bhist left
    blank, and adds jobs whose events have rotated out of `lsb.events`.
  - `export_lsf_data.sh` left `user`, `job_name`, `exit_status` and `status`
    blank and wrote `1` for missing `cpus` and `nodes` (#25).
  - `nodelist` keeps bhist's host order instead of changing from run to run.
  - `qos` is the job's service class, and is no longer a copy of the project.
- **UGE: `submit_time` and `walltime_used` were always blank.**
  `export_uge_comprehensive.sh` read `submission_time`, but qacct prints
  `qsub_time`, and needed two spaces after each key, but qacct puts one after
  `ru_wallclock`. Times written with an `s` suffix are read. In
  `export_uge_data.sh`, every date column is now ISO 8601 (other qacct date
  formats were passed through as they were), and blocks without a
  `jobnumber`, such as text before the first record, are no longer written as
  rows with a blank `job_id` (#55).
- **UGE: `export_uge_cluster_config.sh` wrote the wrong values.** In text
  mode it assumed the pre-6.2u5 column layout, so on current qhost `load_avg`
  held the thread count and `mem_total_mb` the load. Columns are now found by
  header name. In XML mode memory and arch were blank: qhost names them
  `mem_total` and `arch_string`. `slots_total` was a copy of the CPU count; it
  now comes from the host's `slots` value in `qhost -F -xml` and is blank when
  qhost doesn't report one, always so in text mode. The summary counts CPUs
  from `num_proc` (#55).
- **PBS: `end_time` was always blank.** The exporters read the record's
  `MM/DD/YYYY HH:MM:SS` timestamp as epoch seconds. They now use the E
  record's `end=` attribute, falling back to that timestamp. `cpus_alloc` now
  counts Torque CPU ranges in `exec_host` (`node1/0-31` is 32 CPUs, not 1),
  and is blank rather than 1 when `exec_host` is empty or unreadable. Memory
  sizes with decimals or `b`/`tb`/`pb` suffixes are read (`1.5gb` was 1 MB,
  `1tb` used was 0). `nodelist` keeps exec_host's order instead of changing
  from run to run (#54).
- **UGE: the job exporters didn't work on a real cluster.** They passed qacct
  `-b`/`-e` dates as `MM/DD/YYYY`, which qacct rejects (it takes
  `[[CC]YY]MMDDhhmm[.SS]`), and left out `-j`, without which qacct prints a
  usage summary instead of job records. Dates are now converted, covering the
  whole first and last day, and `-j` is passed. The command line still takes
  `MM/DD/YYYY`. A failed qacct now shows its message only with `VERBOSE=1`
  (#46).
- **LSF: exports missed jobs.** bhist read only the current `lsb.events`, so
  rotated history was dropped, and showed only the caller's jobs: `-a` means
  "finished and unfinished", not "all users". The exporters now run
  `bhist -u all -n 0` and `bacct -u all`. If `-u all` is refused, the export
  says it holds only your own jobs and logs a warning. "No matching job found"
  is an empty export, not a failure (#47).
- **Tests**: the mock `qacct` and `bhist` now check their arguments like the
  real commands, which is why #46 and #47 went unnoticed.
- **PBS**: `export_pbs_comprehensive.sh` skipped compressed accounting files
  (`YYYYMMDD.gz`, `.bz2`): a basic-regex `sed` never removed the suffix. It
  also checked the files only after parsing them, stopped with "unbound
  variable" when `PBS_HOME` was unset, and ignored `PBS_ACCT_DIR`, which its
  own error message told users to set (#50).
- **UGE**: `export_uge_comprehensive.sh` stopped with "unbound variable" when
  `SGE_ROOT` was unset, and now honors `SGE_CELL`.

### Security
- **Bandit** now scans all of the Python. It only saw `.py` files, so the
  embedded code had never been scanned. Its findings are fixed: silent
  `except Exception: pass` blocks around number and time parsing now catch only
  conversion errors, and `qhost -xml` output with a DTD or entity declarations
  is refused before parsing (#8).
- Python runs with `-B`, so exporters run under `sudo` don't leave root-owned
  `__pycache__` directories in the checkout (#8).
- **Job exports are now owner-only (600).** They hold real user, group and
  account names but were created with the default umask, usually readable by
  every local user. The scripts now set `umask 077`, so exports, checksums and
  config exports are private from the moment they are created. After an export
  under `sudo`, `chown` the files before anonymizing them as yourself (#49).
- **HTCondor**: the days argument was written unchecked into the
  `condor_history` constraint expression. It must now be a whole number from 1
  to 36500 (#48).

## [1.4.1] - 2026-12-15

Security release. Upgrade if you run any exporter or the anonymizer, especially
under `sudo`.

### Security
- **All scripts**: embedded Python now runs with `python3 -I`. It ran as
  `python3 -`, which puts the current directory first on `sys.path`, so a
  planted `csv.py` (or any imported module name) in the directory where an
  exporter or the anonymizer ran would execute with the caller's privileges,
  including root under `sudo`. Isolated mode also ignores `PYTHONPATH` and the
  user site directory (#41).

### Fixed
- **Cluster config bundle**: `export_cluster_configs_all.sh` wrote no UGE, PBS
  or LSF config. Each parser ran without its arguments, followed by a
  `python3 -` with no program that waited on the terminal. With that fixed:
  the PBS parser no longer turns every attribute line into a node, and LSF
  `cpus` comes from `lshosts` (blank without it) while `max_jobs` is bhosts'
  `MAX`, where they held `MAX` and the current job count (#42).

## [1.4.0] - 2026-12-15

Adds project grouping to the anonymizer and fixes bugs found after 1.3.0.
One output change for CSV readers: `mem_used` from `export_uge_data.sh` is now
a number of MB, where it used to be the raw `qacct` text (`52.000G`).

### Added
- **Anonymizer**: `--project-pattern REGEX` adds a `project` column that links
  accounts holding the same project number in their name, for example
  `proj123_general` and `proj123_cds`. Project IDs are kept in the mapping
  file, so they match across files and periods. With the option, all new
  IDs (projects, accounts, groups, users and so on) are numbered in random
  order, so they don't follow the order of the real project numbers. Accounts
  that don't match get a blank project. Real account names, project numbers
  and the pattern aren't printed or logged. Without the option the output is
  unchanged, and v1.3.0 mapping files still load (#36).

### Fixed
- **UGE**: `mem_used` is in MB in both UGE exporters. `export_uge_comprehensive.sh`
  read a `maxvmem` without a suffix as MB, though `qacct` prints a plain number
  in bytes, so it could be off by a factor of a million. `export_uge_data.sh`
  wrote the raw `qacct` text, such as `52.000G`. Both now use one conversion that
  reads the SGE/UGE (`G`) and Son of Grid Engine (`GB`) forms, and Son of Grid
  Engine's `ru_maxrss`, which it prints with byte suffixes although the value is
  in KB. A `0` means not collected and is now blank (#31).
- **Anonymizer**: the default SLURM partition, which `sinfo` writes with a
  trailing `*` in cluster config files (`compute*`), gets the same ID as in
  job files (`compute`). The `*` is kept: `partition_0001*` (#35).
- **Date checks (all schedulers)**: months and days `08` and `09` no longer
  print `value too great for base`. The export itself was not affected (#33).
- **Anonymizer**: the SLURM `runaway` column (yes, no or blank) is on the
  list of reviewed columns, so it no longer triggers the warning that it may
  contain identifying data (#33).
- **Lint**: `./lint_python.sh` failed on every run. `pyproject.toml` set
  `target-version = "py36"`, which current ruff rejects. The extractor only
  matched `python3 << 'PYTHON_EOF'`, so it skipped the 16 blocks written as
  `python3 - args << 'PYTHON_EOF'`. A non-zero block count from its helper
  also aborted the script under `set -e`. The target is now `py37`, the ruff
  settings are under `[tool.ruff.lint]`, and all 19 embedded blocks plus
  `standardize_cluster_config.py` are linted (#28).
- **Lint**: fixed the 77 findings this exposed: bare `except:` became
  `except Exception:`; also redundant `open()` modes, import order, unused
  and duplicate imports, `set(...)` generators, `lambda` assignments and
  unused loop variables. No behavior change apart from `except Exception:`,
  which no longer swallows `KeyboardInterrupt` and `SystemExit` (#28).

### Changed
- **CI**: the ruff step now fails the build on findings (#28).

## [1.3.0] - 2026-12-14

Data-correctness and anonymization release. Several CSV columns change
meaning or format; see "Changed" before upgrading anything that reads the
exports.

### Changed (breaking for CSV readers)
- **All exporters**: values the scheduler didn't report are now blank.
  Previously several exporters wrote `1` (CPUs, nodes) or `unknown`
  (group), which can't be told apart from real values. Readers that expect
  a number in every cell need to handle blanks (#25).
- **SLURM**: `mem_req` no longer keeps the `c` suffix (`2Gc` is now `2G`).
  The new `mem_req_basis` column says whether it is `per_node`, `per_cpu`
  or the `job` total (#25).
- **UGE**: `nodes` is blank when the PE layout can't be known. The estimate
  that assumed 24 cores per node moved to a new `nodes_estimated` column
  (#25).
- **UGE (`export_uge_data.sh`)**: `maxvmem` / `ru_maxrss` are memory used,
  not requested. They moved from `mem_req` to a new `mem_used` column, and
  `mem_req` is blank (#25).
- **HTCondor**: the string `undefined` that `condor_history` prints for a
  missing attribute is now written as a blank.
- **Anonymizer**: group IDs are now zero-padded numbers (`group_0001`)
  instead of letters (`group_A`), which ran into punctuation after 702
  groups (#22).
- **Anonymizer**: `job_name` is blanked by default. Use `--job-names hash`
  for a keyed per-user hash, or `--job-names keep` to pass names through
  (#18).
- **Anonymizer**: the mapping file is now JSON and is reused when it
  already exists, so the same name gets the same ID across files and export
  periods. Mapping files from 1.2 and earlier are refused rather than
  overwritten (#22).
- **Anonymizer**: IDs are assigned in sorted name order, not order of
  appearance, so they no longer depend on row order (#22).

### Fixed
- **SLURM**: `mem_used` was blank on every job, because `sacct` records
  memory on step rows and the exporter dropped them. Step rows are now read
  and merged into their job, keeping the largest `MaxRSS`, and output is
  still one row per job. Input is streamed rather than loaded into memory
  (#19).
- **SLURM**: `cpu_time_used` was blank for any `TotalCPU` under an hour
  with fractional seconds (`38:12.417`). Every `[D-][HH:]MM:SS[.fff]` form is
  now parsed, and values that still can't be parsed are counted in a warning
  (#20).
- **SLURM**: the field coverage summary looked only at the last job, and an
  empty date range crashed the export. Coverage now counts every row, and an
  empty range writes a header-only CSV and exits 0 (#21).
- **PBS**: `export_pbs_comprehensive.sh` set `nodes` to `1` before reading
  `exec_host`, so the node count from the hosts a job ran on was never
  used. `export_pbs_data.sh` read a Torque node spec such as `2:ppn=8` as
  a CPU count (#25).
- **SLURM**: sacct fields are read by header name rather than position, and a
  `|` inside a job name no longer shifts every later field.
- **SLURM**: step rows whose job row is missing, and rows with too few
  fields, are counted in a warning rather than skipped silently.
- **Anonymizer**: `account`, `partition`, `queue`, `qos`, `reservation` and
  `pe_name` were passed through in the clear. They are now mapped to IDs.
  `account` is no longer skipped when a `user` column exists (#18).
- **Anonymizer**: multi-node lists such as `node[001-002]` became one
  unrelated ID. Host lists are now expanded and each host mapped, so a host
  gets the same ID alone or in a list. PBS `exec_host` suffixes are kept
  (#22).
- **Anonymizer**: printed every real name and its ID to the terminal.
- **Anonymizer**: read columns with `cut -d','`, which split quoted cells
  containing commas. All CSV handling now uses Python's `csv` module.
- **Anonymizer**: printed "can now be safely shared" regardless of what it
  left in the clear. It now reports how every column was handled, and says
  the output can be shared only when no column passed through unreviewed
  (#18).

### Added
- **SLURM**: new columns at the end of the row: `eligible_time`,
  `walltime_req` (seconds), `gpu_req` (from `ReqTRES`, so GPU demand of
  jobs that never started is kept), `wait_reason` and `mem_used_total`
  (memory summed over a step's tasks, from `TRESUsageInTot`) (#23).
- **SLURM**: `runaway` column flags jobs that accounting still shows as
  running but the controller no longer knows. It uses a read-only `squeue`
  snapshot matched on raw job ID and submit time, and never calls
  `sacctmgr`. Flagged rows are not changed. The export prints their count
  and core-hours (#26).
- **Anonymizer**: `--yes` to continue past data-check warnings in
  non-interactive runs, which previously stopped them.
- `tests/test_anonymize.bats`: 26 tests covering #18 and #22.
- SLURM fixture rewritten to match real `sacct` output: memory on step
  rows, all `TotalCPU` forms, pending, held, cancelled, array, hetjob and
  runaway jobs, plus an empty export. Adds 35 parser tests and 6 integration
  tests.
- Missing-value fixtures for every scheduler, with 16 tests checking that
  nothing is filled in (#25).

## [1.2.6] - 2026-05-29

### Fixed
- **PBS**: `export_pbs_data.sh` now honors the `PBS_ACCT_DIR` environment
  variable as documented in its own error message. Previously the accounting
  directory was hardcoded to `/var/spool/pbs/...` and the advertised override
  had no effect.

### Added
- **PBS**: end-to-end integration test in `tests/test_integration.bats`,
  completing integration coverage for all five supported schedulers
  (SLURM, LSF, UGE, HTCondor, PBS). Closes #2.

### Changed
- **CI**: the full bats test suite (`tests/`) now runs in GitHub Actions
  alongside the existing test harness, so the project's most comprehensive
  tests guard every push and pull request.
- **Style**: applied ShellCheck autofixes (SC2250 brace-wrapped variables,
  SC2292 `[[ ]]` test syntax) across all 22 scripts, reducing ShellCheck
  findings from 950 to 86. No behavioral changes. Remaining nuanced findings
  tracked in #7.

## [1.2.5] - 2026-05-19

### Added
- **All schedulers**: `VERBOSE=1` and `DEBUG=1` environment variable flags for
  diagnosing field-mapping problems without modifying scripts.
  - `VERBOSE=1` — prints the first lines of raw scheduler command output
    (sacct, bhist, qacct, condor_history, PBS accounting files) to stderr
    before parsing, so you can immediately see what the scheduler returned
    and in what format.
  - `DEBUG=1` — prints a per-record field trace to stderr showing how many
    fields were populated and which ones are empty for every parsed job.
  - **Field coverage summary** (always on, no flag needed) — after every
    export, prints a table showing what percentage of records have each
    column populated. Columns at 0% are flagged `← empty`; columns below
    50% are flagged `← partial`. Surfaces silent field-name mismatches
    (e.g. LSF 9.x vs 10.x) without requiring debug mode.
- **README**: New "Verbose and Debug Modes" section under Troubleshooting
  documenting all three diagnostic features with example output and
  guidance on combining modes.
- **21 new tests** in `tests/test_debug_modes.bats` covering field coverage
  summary, VERBOSE output, DEBUG trace, and correctness of CSV output when
  both modes are enabled.
- `run_python_block` helper moved to `tests/helpers.bash` so it is available
  to all test files (was previously only in `test_parsers.bats`).

## [1.2.4] - 2026-05-19

### Fixed
- **LSF**: `lshosts -w` parser now logs the detected column layout (7-col LSF 9.x,
  9-col LSF 10.x) and emits a `Warning` to stderr if the count is neither, naming
  the host — previously silently wrote wrong or empty CPU/memory values.
- **LSF**: `bhist -l` parser counts records where all time fields (submit, start, end)
  are empty after parsing and warns with a count and suggested cause (field names
  differ from expected LSF version). Previously produced a valid-looking CSV where
  every time column was blank with no indication of why.

## [1.2.3] - 2026-05-19

### Added
- **All Schedulers**: `scheduler` and `scheduler_version` columns added as the first two
  fields in every export CSV. Version is detected at runtime from the scheduler CLI
  (`sinfo --version`, `lsid`, `qstat --version`, `qconf -help`, `condor_version`).
  Downstream analysis scripts can now identify data source without relying on filenames.
- **HTCondor Export**: `gpu_req` column capturing `RequestGPUs` field (HTCondor 8.9+);
  normalised to empty string when field is absent (`undefined`) on older versions.
- **Unit test suite**: 126 bats tests covering validation logic, per-scheduler Python
  parsers, and end-to-end integration with mocked scheduler commands.
- **RHEL8 Docker test image** (`tests/Dockerfile.rhel8`): reproduces NC State's bash 4.4
  environment for portability verification — `docker build` + `docker run` to confirm.
- **Scheduler fixture data** for all 5 schedulers under `tests/fixtures/`, including
  LSF 9.x variants (`bhist_l_9x.txt`, `lshosts_w_9x.txt`).

### Fixed
- **All export scripts**: Python heredoc blocks were invoked as `python3 << 'EOF'` then
  re-invoked separately as `python3 - "$args"` after `EOF`. The heredoc ran immediately
  with no argv, crashing on `sys.argv[1]` (`IndexError: list index out of range`). Fixed
  by merging args into the heredoc line: `python3 - "$args" << 'EOF'`. Affected all 11
  export scripts across all 5 schedulers.
- **validation.sh**: Three bash regex portability bugs causing
  `syntax error in conditional expression: unexpected token ';'` on bash 4.x (RHEL/CentOS):
  - `[[ =~ alternation ]]` split into separate `||` conditions
  - `[;\|\&\>\<]` bracket-class with backslashes replaced with `case` glob
  - Null-byte `=~` check replaced with `tr -d '\0'` length comparison
- **validation.sh**: `sanitize_input` stripped `-` from input, causing SLURM dates
  (`2024-01-15`) to fail format validation after sanitization.
- **security_logging.sh**: `log_info` and `log_error` called throughout but never defined;
  added as thin wrappers around `log_security_event`.
- **LSF**: `lshosts -w` LSF 9.x has 7 columns (no `ncores`/`nthreads`); code assumed 9.
  Auto-detect column count from header; index correctly per version.
- **LSF**: Memory field in `lshosts` can carry unit suffix (`128G`) on some installs;
  added `parse_lshosts_memory()` to handle raw MB int, G, T, K, M suffixes.
- **LSF**: `bhist -l` field names differ between 9.x and 10.x — added aliases:
  `Submit Time` (was `Submitted Time`), `Memory Utilized` (was `MAX MEM`),
  `Finish Time` / `Done` (was `Completed`).
- **LSF**: Space-padded single-digit day dates (`Jan  1`) silently dropped; normalise
  with `re.sub(r'\s+', ' ')` before `strptime`.
- **LSF**: `export_lsf_cluster_config.sh` — `ncpus` key set in host dict but missing
  from `fieldnames`, causing `ValueError` on write.
- **SLURM**: `ReqMem` `n` suffix (per-node marker) stripped; `c` suffix (per-core)
  preserved as-is — was silently passed through raw in both cases.
- **SLURM**: `TotalCPU`/`Elapsed` = `INVALID` or `Unknown` (pre-18.x clusters) now
  returns empty string instead of crashing with unpack error.
- **UGE**: `ru_wallclock` — the actual field name emitted by qacct — was never handled;
  only `wallclock` was. Walltime was empty for every job. Fixed in both
  `export_uge_data.sh` and `export_uge_comprehensive.sh`.
- **HTCondor**: `CompletionDate == 0` for held/incomplete jobs produced
  `1970-01-01 00:00:00` as `end_time`; now correctly returns empty string.
- **HTCondor**: `export_htcondor_data.sh` group extraction preferred `AcctGroup`
  (plain name, no dot) over `AccountingGroup` (dot-notation `group.user`);
  reversed priority to use `AccountingGroup` first.

## [1.2.2] - 2026-02-19

### Fixed
- **UGE Export**: Correct `ru_maxrss` to serve as fallback for `mem_used` (not `mem_req`)
  - `ru_maxrss` is "Maximum Resident Set Size" — actual memory **used**, not requested
  - Previously, `ru_maxrss` populated `mem_req` instead of `mem_used` when `maxvmem` was missing
  - This caused `mem_used` to remain blank for jobs where `maxvmem` was unavailable
  - Fix: check and set `mem_used` (with `ru_maxrss` as fallback source)
- **UGE Export**: Anchor `maxvmem` parsing regex to prevent partial string matches
- **HTCondor Export**: Use cumulative CPU fields for jobs that restart
  - Added `CumulativeRemoteSysCpu` and `CumulativeRemoteUserCpu` to `condor_history` query
  - Previously, `RemoteSysCpu + RemoteUserCpu` only captured the **last execution** for restarted jobs
  - Fix: prefer cumulative fields (accurate across all executions); fall back to non-cumulative
- **HTCondor Export**: Use `RemoteWallClockTime` for walltime (cumulative across restarts)
  - Added `RemoteWallClockTime` to `condor_history` query
  - Previously, `CompletionDate - JobStartDate` only measured the **last execution's** duration
  - Fix: prefer `RemoteWallClockTime` (cumulative); fall back to last-execution duration
- **HTCondor Export**: Document `MemoryUsage` units (MB) and `LastRemoteHost` limitation for multi-slot jobs

## [1.2.1] - 2026-02-19

### Fixed
- **SLURM Export**: Skip job step records in sacct output to prevent duplicate rows and ensure accurate resource usage data
  - `sacct` returns both job-level records (`12345`) and step records (`12345.batch`, `12345.0`) in the same output
  - Without filtering, each job appeared 2-3 times in the CSV
  - At the job level, SLURM aggregates `MaxRSS` as the max across all steps, so `mem_used` is correctly populated without reading step records
  - Array jobs (`12345_1`) are correctly kept; array steps (`12345_1.batch`) are skipped
  - Ensures accurate `mem_used`, `cpu_time_used`, and `walltime_used` values
- Unit tests for Python functions (#1)
- Integration tests with mock scheduler data (#2)
- Performance benchmarks and profiling (#3)
- Code coverage reporting (#4)
- Docker-based testing environment (#5)
- Multi-scheduler CI testing matrix (#6)
- Address ShellCheck style recommendations (#7)
- Refactor export scripts to reduce code duplication (#8)
- Configurable output formats (JSON, Parquet) (#9)
- Incremental exports with state tracking (#10)

## [1.2.0] - 2026-02-13

### Added

**Multi-Scheduler Enhancements** - Quick wins series bringing all schedulers closer to SLURM parity

- **Enhanced PBS Export** (#13): Resource usage metrics for accurate SU calculations
  - **New columns**: `mem_used`, `cpu_time_used`, `walltime_used`, `cpus_alloc`
  - **Column count**: Increased from 14 to 18 columns (56% → 72% of SLURM)
  - **Resource comparison**: Compare requested vs. actual usage
  - **CPU allocation tracking**: Count actual CPUs from exec_host format
  - **Key insight**: Data was already being parsed but not exported
  - **Impact**: +4 columns, enables accurate SU calculations

- **Enhanced LSF Export** (#14): QoS and priority for priority-based accounting
  - **New columns**: `qos`, `priority`
  - **Column count**: Increased from 18 to 20 columns (72% → 80% of SLURM)
  - **QoS detection**: Project Name or Service Class
  - **Priority tracking**: Job priority value from bhist -l
  - **Fair share analysis**: Track QoS usage distribution
  - **Dual mapping**: Project Name serves as both account and qos
  - **Impact**: +2 columns, enables priority-based SU multipliers

- **Enhanced UGE Export** (#15): Priority and CPU allocation tracking
  - **New columns**: `priority`, `cpus_alloc`
  - **Column count**: Increased from 19 to 21 columns (76% → 84% of SLURM)
  - **Priority tracking**: Job priority value from qacct
  - **CPU allocation**: Actual CPUs allocated (from slots field)
  - **Most complete**: Now has 21 columns - most feature-complete traditional scheduler
  - **UGE advantage**: Includes unique PE tracking (pe_name, slots)
  - **Impact**: +2 columns, closest to SLURM parity

- **Enhanced HTCondor Export** (#16): Status and priority tracking
  - **New columns**: `status`, `priority`
  - **Column count**: Increased from 17 to 19 columns (68% → 76% of SLURM)
  - **Status mapping**: Human-readable job status (IDLE, RUNNING, COMPLETED, HELD, etc.)
  - **Priority tracking**: Job priority value from ClassAds
  - **Job lifecycle**: Track job state changes and held jobs
  - **Debugging support**: Identify held or problematic jobs
  - **Impact**: +2 columns, enables job lifecycle analysis

### Fixed
- **PBS Export**: Fixed fieldnames mismatch (was `cpus`, should be `cpus_req`)

### Changed
- **Documentation**: Updated README.md with column counts and new features for all schedulers
- **CHANGELOG**: Comprehensive documentation of all enhancements

### Summary

**Total Impact:**
- **4 schedulers enhanced** (PBS, LSF, UGE, HTCondor)
- **10 new columns** added across all schedulers
- **All schedulers now at 72-84%** of SLURM's capabilities (up from 56-76%)
- **~4 hours total effort** (all from readily available data)

**Column Count Progression:**
- PBS: 14 → 18 (+4 columns)
- LSF: 18 → 20 (+2 columns)
- UGE: 19 → 21 (+2 columns)
- HTCondor: 17 → 19 (+2 columns)

**New Capabilities:**
- Resource usage comparison (requested vs actual)
- Priority-based fair share analysis
- QoS-specific accounting
- Job lifecycle tracking
- Accurate Service Unit calculations

## [1.1.0] - 2026-02-13

### Added
- **Enhanced SLURM Export** (#12): GPU, node type, and QoS data for advanced Service Unit calculations
  - **New columns**: `partition`, `qos`, `priority`, `reservation`, `gpu_count`, `gpu_types`, `node_type`
  - **GPU Detection**: Automatic parsing of TRES allocation format
    - Extracts total GPU count and GPU types (e.g., "v100:2,a100:1")
    - Supports heterogeneous GPU jobs (multiple GPU types)
    - Sorted by count descending (dominant type first)
  - **Node Type Classification**: Multi-tier detection logic
    - Hardware-based (GPU count > 0 → "gpu")
    - Partition name patterns (highmem, largemem, gpu)
    - QoS policy hints (gpu-qos, highmem-qos)
    - Default fallback ("compute")
  - **Scheduling Information**: Partition, QoS, priority, and reservation data
  - **Column count**: Increased from 18 to 25 columns
  - **Backward compatible**: New columns added at end, empty strings for missing data
  - **Performance**: Lightweight regex parsing with <10% overhead

### Changed
- SLURM export now queries 5 additional sacct fields (Partition, QOS, Priority, Reservation, AllocTRES)
- Updated job data format documentation with 7 new columns
- Added GPU tracking and node classification examples to README

### Removed
- Dead code block (54 lines) from SLURM export script that never executed

## [1.0.0] - 2026-02-12

### Added
- **Scheduler Support**: Export job data from SLURM, IBM Spectrum LSF, PBS/Torque, UGE/SGE, and HTCondor
- **Job Data Export**: Comprehensive job history export with all scheduler-specific fields
- **Cluster Configuration Export**: Separate scripts for exporting cluster configuration
- **Data Anonymization**: Cryptographic anonymization with SHA256 hashing and consistent mapping
  - Anonymize usernames, groups, accounts, hostnames
  - Preserve data patterns for analysis
  - Bidirectional mapping files for reference
- **Input Validation**: Protection against command injection and path traversal attacks
  - Date format validation for all schedulers
  - File path validation with absolute path checks
  - Special character sanitization
- **Security Logging**: Comprehensive security audit logging
  - Export start/complete logging
  - Validation failure tracking
  - Permission issue logging
  - Security event recording
- **Security Features**:
  - SHA256 checksum generation and verification
  - Secure file permissions (600) on sensitive files
  - CSV column data validation
  - Array content validation before processing
  - Error message sanitization (VERBOSE mode)
- **Automated Security Scanning**:
  - Bandit Python security scanner
  - ShellCheck Bash security linter
  - Snyk dependency vulnerability scanner
  - 18 security fuzzing tests (command injection, path traversal, input length, special characters)
- **Testing Infrastructure**:
  - Test harness with 9 core tests
  - Security fuzzing test suite with 18 tests
  - Python linting with Ruff
  - Automated CI/CD with GitHub Actions
- **Documentation**:
  - Comprehensive README with Quick Start guide
  - TESTING.md with complete testing documentation
  - SECURITY.md with security policy and vulnerability reporting
  - SECURITY_SETUP.md with tool setup instructions
  - PROJECT_MANAGEMENT.md with GitHub workflow guide
  - CLAUDE.md with AI assistant instructions
- **Project Management**:
  - GitHub Issues with comprehensive label taxonomy (33 labels)
  - Milestones for release planning (v1.0, v1.1, v1.2, Future)
  - Project board for visual tracking
  - 10 enhancement issues for future development
- **Security Badges**: GitHub Actions and Snyk badges showing real-time security status

### Security
- **Security Grade A** (independently verified)
- Input validation blocks all 18 tested injection attack patterns
- Zero security issues found by Bandit (174 lines scanned)
- Zero critical errors found by ShellCheck
- Zero known vulnerabilities (Snyk)
- All security tests passing in CI/CD

### Infrastructure
- GitHub Actions workflow for automated security checks
- Pre-commit quality checks script (`run_checks.sh`)
- Configuration files: `.bandit`, `.shellcheckrc`, `pyproject.toml`
- Shell script quality validation
- Python syntax and import validation

## [0.1.0] - Initial Development

### Added
- Initial scheduler export scripts
- Basic anonymization functionality
- Core documentation

---

## Version History

- **[1.4.1]** - 2026-12-15 - Security: embedded Python no longer imports from the working directory; config bundle fixed
- **[1.4.0]** - 2026-12-15 - Anonymizer project grouping, UGE memory in MB, lint fixed
- **[1.3.0]** - 2026-12-14 - Full anonymization, SLURM step usage and runaway flag, no made-up values
- **[1.2.6]** - 2026-05-29 - PBS integration test, bats in CI, shellcheck autofix
- **[1.2.5]** - 2026-05-19 - VERBOSE/DEBUG diagnostic modes, field coverage summary
- **[1.2.4]** - 2026-05-19 - LSF graceful empty-column warnings
- **[1.2.3]** - 2026-05-19 - Bash 4.x portability, LSF 9.x compatibility, bats test suite
- **[1.2.2]** - 2026-02-19 - Fix UGE mem_used and HTCondor cumulative resource usage
- **[1.2.1]** - 2026-02-19 - Fix SLURM duplicate rows from sacct step records
- **[1.2.0]** - 2026-02-13 - Multi-scheduler enhancements (PBS, LSF, UGE, HTCondor)
- **[1.1.0]** - 2026-02-13 - Enhanced SLURM export with GPU tracking
- **[1.0.0]** - 2026-02-12 - Production ready release
- **[0.1.0]** - Initial development

## Links

- **Repository**: https://github.com/scttfrdmn/scheduler-job-export
- **Issues**: https://github.com/scttfrdmn/scheduler-job-export/issues
- **Releases**: https://github.com/scttfrdmn/scheduler-job-export/releases
- **Keep a Changelog**: https://keepachangelog.com/
- **Semantic Versioning**: https://semver.org/
