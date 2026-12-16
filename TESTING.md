# Testing and Linting

This repository includes test and linting infrastructure to ensure code quality.

## Quick Start

Run all checks at once:

```bash
./run_checks.sh
```

This runs both tests and linting (if available).

## Running Tests

Test harness validates:
- Python availability and version
- Bash version compatibility
- Script executability
- Python syntax in `lib/`
- Standard library imports
- Anonymization functionality
- Documentation completeness
- Shell script quality (if shellcheck available)

```bash
./test_exports.sh
```

**Expected output:**
```
================================================================
TEST SUMMARY
================================================================

Tests passed: 7
Tests failed: 0

✓ ALL TESTS PASSED
```

### Unit and integration tests (bats)

The `tests/` directory holds the [bats](https://github.com/bats-core/bats-core) suite, which `run_checks.sh` and CI run:

```bash
bats tests/
```

| File | Covers |
|---|---|
| `tests/test_parsers.bats` | Each exporter's parser, run on fixture output in `tests/fixtures/` |
| `tests/test_integration.bats` | Each export script end to end, with mocked scheduler commands |
| `tests/test_anonymize.bats` | Anonymizer: which columns are anonymized, ID stability across files and row orders, host list expansion, job name modes, mapping file format and permissions, `--project-pattern` project column |
| `tests/test_debug_modes.bats` | `VERBOSE=1`, `DEBUG=1` and the field coverage summary |
| `tests/test_validation.bats` | `validation.sh` date, days, path and injection checks |
| `tests/test_export_common.bats` | What every job exporter shares through `lib/common.sh`: 600 output and checksum, audit log entries, date defaults and range checks, the HTCondor days argument, PBS compressed accounting files, next-steps text that names only real files |
| `tests/test_su_report.bats` | `su_report.sh`: SU columns and summaries, weights and custom formulas, `--period`, JSON Lines, refusing formulas that aren't arithmetic, option and path checks, anonymizing the summaries with the job export's mapping |
| `tests/test_formats_incremental.bats` | The options every job exporter takes: `--format` (JSON and JSON Lines output, checksum, conversion in the anonymizer), `--incremental` (first run, up to date, state from each date format, `--state-file`, `--reset`, bad or foreign state files, HTCondor's window, SLURM's ended-jobs query and whole end day, UGE's lookback and end-time filter), and option errors |

### Python unit tests

`tests/unit/` holds unit tests for the functions in `lib/sjexport/`, written with
the standard library's `unittest`, so they need nothing installed. `run_checks.sh`
and CI run them:

```bash
./run_unit_tests.sh          # all of them
./run_unit_tests.sh -v       # one line per test
./run_unit_tests.sh -k Runaway   # tests whose name matches
```

pytest finds the same tests if you prefer it (`pytest tests/unit`);
`tests/unit/conftest.py` puts `lib/` on the path.

There is one file per module (`test_<module>.py`). The bats suite runs each
exporter end to end; the unit tests pin down the edge cases one function at a
time: duration and memory formats, TRES strings, step merging, host list
expansion, ID assignment, the mapping file. Unit-test a parser by calling its
functions with small inline strings rather than adding fixture files. The tests
must pass on Python 3.6, the oldest version the scripts support:

```bash
docker run --rm -v "$PWD":/src:ro -w /src -e PYTHONPATH=/src/lib python:3.6-slim \
    python3 -B -m unittest discover -s tests/unit -t tests/unit
```

### Coverage

`./run_coverage.sh` measures how much of `lib/sjexport/` the tests run: the unit
tests, plus every module the bats suite runs through the exporters. It needs
the `coverage` package (`pip install coverage`); the exporters themselves still
need only the standard library. It fails below 90% (`COVERAGE_FAIL_UNDER=85`
to change that).

```bash
./run_coverage.sh            # table with the lines each module misses
./run_coverage.sh --html     # also coverage_html/index.html
```

The bats tests run the scripts from temporary directories, so `.coveragerc`
names the package (`source_pkgs = sjexport`) rather than a path, and
`lib/sje.py` starts coverage in each subprocess when `COVERAGE_PROCESS_START`
is set. Nothing changes when it isn't set.

Shell script coverage uses [kcov](https://github.com/SimonKagstrom/kcov). If
kcov is installed, `KCOV=1 ./run_coverage.sh` also writes `coverage_bash/`. Or
use its image:

```bash
docker run --rm -v "$PWD":/src -w /src kcov/kcov bash -c \
    'apt-get update && apt-get install -y bats python3 && kcov --include-path=/src \
     --exclude-path=/src/tests,/src/lib/sjexport coverage_bash bats tests/'
```

CI runs both. The Python job fails below 90%; the kcov job is informational.
Each job puts its total on the run's summary page and uploads its HTML report
as an artifact (`coverage-html`, `coverage-bash`). No coverage service gets
the code or the reports, and there is no badge.
### Docker

`tests/docker/` is a test environment that needs no scheduler. Its image is
Rocky Linux 8 (bash 4.4, Python 3.6, the oldest versions the scripts support),
and `tests/docker/mock-bin/<scheduler>/` holds mock scheduler commands
(`sacct`, `bhist`, `qacct`, `pbsnodes`, `condor_history`, ...) that print the
fixtures in `tests/fixtures/`.

```bash
docker compose run --rm tests        # unit, bats, harness, security and smoke tests
docker compose run --rm lsf          # LSF exporters end to end, then anonymized
docker compose run --rm lsf bash     # a shell with only the LSF mocks on PATH
docker compose run --rm slurm ./export_with_users.sh 2024-01-15 2024-01-15
```

There is one service per scheduler (`slurm`, `lsf`, `pbs`, `uge`, `htcondor`).
Each runs `tests/docker/smoke.sh <scheduler>`: every exporter for that
scheduler on a day of the fixtures, then a check that each CSV has rows, is
mode 600 and has its checksum, then the anonymizer and `su_report.sh` on the
job CSV, and the main job exporter once more with `--incremental --format
jsonl` (JSON Lines output and state file, both 600). The smoke test also runs without Docker (`tests/docker/smoke.sh all`). Rebuild the image
after changing files (`docker compose build`).

### Performance

`tests/bench/bench.py` times every scheduler's main exporter, the JSON Lines
conversion, the anonymizer and `su_report.sh`, and measures their peak memory:

```bash
python3 -I tests/bench/bench.py                       # 1K, 10K and 100K jobs
python3 -I tests/bench/bench.py --jobs 1000000 --schedulers slurm,lsf
python3 -I tests/bench/bench.py --jobs 100000 --check # fail on a missed target
```

`tests/bench/generate.py` makes the input: each scheduler's fixture records,
repeated with new job IDs, 500 users and 100 accounts, in the scheduler's own
format. The exporters read it through the mock commands in
`tests/docker/mock-bin`, so the whole script runs, not only the parser.
The generated files are large (about 1 GB of qacct output for 1M jobs); set
`TMPDIR` to a disk with room.

The targets, from #3: export 100K jobs in under 2 minutes, anonymize them in
under 30 seconds, and keep every step under 500 MB. `--check` scales the time
targets to the job count and also fails if a step writes a different number
of rows than there are jobs. CI runs it at 100K jobs (`benchmarks` in the test
matrix) and adds the table to the run's summary.

Measured on a laptop (Apple silicon, macOS, Python 3.15):

| Step | 100K jobs | 1M jobs | Peak memory |
|---|---:|---:|---:|
| SLURM export | 2.0 s | 18 s | 16 MB |
| SLURM export, `--format jsonl` | 2.6 s | 24 s | 16 MB |
| Anonymize (SLURM export) | 1.3 s | 12 s | 21 MB |
| `su_report.sh` (SLURM export) | 1.1 s | 10 s | 17 MB |
| LSF export (bhist and bacct) | 13 s | 185 s | 64 MB (99 MB at 1M) |
| PBS export | 1.7 s | 16 s | 16 MB |
| UGE export | 3.9 s | 41 s | 15 MB |
| HTCondor export | 1.2 s | 12 s | 13 MB |

Every step streams, so memory stays nearly flat as the job count grows. The LSF
exporter reads bacct first and keeps its records in a temporary SQLite file
(owner-only, removed when the export ends) while bhist's records stream past;
with Python built without `sqlite3` it keeps them in memory, about 1.2 KB a
job. LSF is the slowest: bhist's text takes more parsing than the other
schedulers' formats, and at 1M jobs much of its time is spent writing the
SQLite file, so it depends on the speed of the disk under `TMPDIR`.

## Running Python Linting

Lint all Python code:

```bash
./lint_python.sh
```

This script:
1. Fails if a shell script embeds Python in a heredoc: Python belongs in
   `lib/sjexport/`, where it is linted, scanned by bandit and unit tested
2. Runs `ruff` on `lib/`, `standardize_cluster_config.py` and `tests/unit/`, and
   exits non-zero on any finding. CI fails on lint findings

**Prerequisites:**
```bash
# Install ruff (fast Python linter)
pip install ruff
# or
pipx install ruff
```

**Configuration:** See `pyproject.toml` for ruff settings. Ruff targets `py37`,
the oldest version current ruff accepts. The scripts themselves must still run on
Python 3.6 with only the standard library, so don't use 3.7+ features such as
`from __future__ import annotations` or dataclasses.

## Security Scanning

### Bandit (Python Security Scanner)

Bandit performs static analysis of Python code to find common security issues.

```bash
./run_bandit.sh
```

**Prerequisites:**
```bash
# Install bandit
pip install bandit
# or
pipx install bandit
```

**What it checks:**
- SQL injection vulnerabilities
- Shell injection risks
- Hardcoded passwords/secrets
- Unsafe YAML loading
- Assert usage in production
- Insecure cryptographic functions
- Subprocess security issues

**Configuration:** See `.bandit` for excluded tests and severity thresholds.

### ShellCheck (Bash Security Linter)

ShellCheck analyzes bash scripts for security issues and best practices.

```bash
./run_shellcheck.sh
```

**Prerequisites:**
```bash
# macOS
brew install shellcheck

# Ubuntu/Debian
apt-get install shellcheck
```

**What it checks:**
- Command injection vulnerabilities
- Unquoted variables that could cause issues
- Missing error handling
- Race conditions (TOCTOU)
- Incorrect conditionals
- Quoting and escaping issues
- Best practice violations

**What it runs on:** every shell file git tracks: the `*.sh` scripts,
`tests/helpers.bash` and the Docker mocks in `tests/docker/mock-bin/`. It runs
`shellcheck -x`, so functions and variables from the files a script sources
(`lib/common.sh`, `validation.sh`, ...) are known.

**Every finding fails it**, style notes included, and CI fails with it.
`.shellcheckrc` enables all optional checks and lists the few that are
disabled, each with its reason. To keep a finding in one place, disable it
there with a comment saying why:

```bash
# $pe_slots is UGE's own name, not a variable
# shellcheck disable=SC2016
rule='$pe_slots'
```

### Security Fuzzing Tests

Comprehensive tests for input validation and injection protection:

```bash
./security_tests.sh
```

Tests protection against:
- Command injection (7 attack patterns)
- Path traversal (3 attack patterns)
- Input length attacks (2 patterns)
- Special characters (5 patterns)

All tests must pass (0 vulnerabilities) before deployment.

## What Gets Tested

### Test Coverage

| Test | Description | Pass Criteria |
|------|-------------|---------------|
| Python availability | Check Python 3.6+ installed | `python3 --version` succeeds |
| Bash version | Check Bash 3.2+ available | Bash major version >= 3 |
| Script executability | All export scripts have +x | All `.sh` files executable |
| Python syntax | Python in `lib/` is valid | Every `lib/` module compiles |
| Standard library | Required modules available | csv, sys, datetime, re, os, etc. |
| Anonymization | Test with sample data | Output creates proper anonymized CSV |
| Documentation | README has key sections | Quick Start, Requirements, etc. present |
| Shell quality | Shellcheck validation | No major shellcheck warnings (optional) |

### Python Code Linting

The linter checks:
- **Code style:** PEP 8 compliance
- **Import order:** Proper import organization (isort)
- **Common bugs:** Flake8-bugbear patterns
- **Comprehensions:** Unnecessary list/dict comprehensions
- **Naming:** PEP 8 naming conventions
- **Modern Python:** Upgrade suggestions for Python 3.6+

**Linter rules:**
- ✓ pycodestyle (E, W)
- ✓ pyflakes (F)
- ✓ isort (I)
- ✓ pep8-naming (N)
- ✓ pyupgrade (UP)
- ✓ flake8-bugbear (B)
- ✓ flake8-comprehensions (C4)

## Continuous Integration

This repository includes automated security checks via GitHub Actions.

### Security Workflow

See `.github/workflows/security.yml` for the complete CI/CD configuration.

**Runs on:**
- Every push to `main`
- Every pull request to `main`

**Security checks performed:**
1. **Bandit:** Python security scanning
2. **ShellCheck:** Bash security linting
3. **Ruff:** Python code quality
4. **Security fuzzing:** Injection attack tests
5. **Test harness:** Full test suite
6. **Snyk:** Dependency vulnerability scanning (main branch only)

### Test matrix

`.github/workflows/tests.yml` runs on the same events:
- **Python versions:** the unit tests on Python 3.6, 3.8, 3.10, 3.12 and 3.13,
  each in the `python:<version>-slim` image
- **Schedulers:** one job per scheduler that runs its service from the Docker
  environment (`docker compose run --rm <scheduler>`)
- **Rocky Linux 8:** every test suite in the Docker image
- **Benchmarks:** `tests/bench/bench.py --jobs 100000 --check`; see
  [Performance](#performance)

The README's Test Matrix badge shows this workflow's result on `main`.

**Viewing results:**
- GitHub Actions tab shows all workflow runs
- Failed checks block pull request merging
- Security issues are reported in workflow logs

### Custom CI Pipeline

Add to your own CI pipeline:

```yaml
# Example GitHub Actions workflow
name: Tests
on: [push, pull_request]
jobs:
  test:
    runs-on: ubuntu-latest
    steps:
      - uses: actions/checkout@v3
      - uses: actions/setup-python@v4
        with:
          python-version: '3.9'
      - name: Install dependencies
        run: |
          pip install ruff bandit
          sudo apt-get install shellcheck
      - name: Run tests
        run: ./test_exports.sh
      - name: Run security checks
        run: |
          ./run_bandit.sh
          ./run_shellcheck.sh
          ./security_tests.sh
      - name: Run linter
        run: ./lint_python.sh
```

## Pre-commit Hooks

Run checks before committing:

```bash
# Add to .git/hooks/pre-commit
#!/bin/bash
./run_checks.sh
```

Or use the `pre-commit` framework:

```yaml
# .pre-commit-config.yaml
repos:
  - repo: local
    hooks:
      - id: test-exports
        name: Test Export Scripts
        entry: ./test_exports.sh
        language: system
        pass_filenames: false
      - id: lint-python
        name: Lint Python Code
        entry: ./lint_python.sh
        language: system
        pass_filenames: false
```

## Manual Testing

Test individual scripts with sample data:

### Test Anonymization

```bash
# Create sample data
cat > test_input.csv << 'EOF'
user,group,account,job_id,nodelist,cpus
alice,research,proj_a,12345,node001,16
bob,physics,proj_b,12346,node002,32
EOF

# Test anonymization
./anonymize_cluster_data.sh \
  test_input.csv \
  test_output.csv \
  test_mapping.txt

# Verify output
cat test_output.csv
# Should show: user_0001, group_0001, account_0001, node_0001, etc.
```

### Test Export Scripts

Since export scripts require actual scheduler data, manual testing requires:

1. **Access to scheduler:** Commands like `sacct`, `bhist`, `qacct`, etc.
2. **Historical data:** Accounting logs with job history
3. **Proper permissions:** May need admin/sudo access

**Example manual test (SLURM):**

```bash
# Test SLURM export with recent jobs
./export_with_users.sh $(date -d '7 days ago' '+%Y-%m-%d') $(date '+%Y-%m-%d')

# Verify output
head -10 slurm_jobs_with_users_*.csv
wc -l slurm_jobs_with_users_*.csv
```

## Troubleshooting

### "ruff: command not found"

Install ruff:
```bash
pip install ruff
# or
pipx install ruff
```

Or skip linting (tests will still run):
```bash
./test_exports.sh  # Tests only, no linting
```

### "shellcheck: command not found"

Shellcheck is optional. Install with:
```bash
# macOS
brew install shellcheck

# Ubuntu/Debian
apt-get install shellcheck

# Or skip this test
```

### Python syntax errors in tests

If tests report syntax errors:

1. **Check Python version:** Requires Python 3.6+
2. **Run directly:** `python3 -I -B lib/sje.py <module> <args>` runs one module
   the way the scripts do

### Test failures after modifications

After editing scripts:

1. **Run tests:** `./test_exports.sh`
2. **Fix syntax:** Address any Python syntax errors
3. **Run linting:** `./lint_python.sh` (if available)
4. **Fix style:** Address linting warnings
5. **Manual test:** Test with real scheduler data if possible

## Adding New Tests

To add tests to `test_exports.sh`:

```bash
# Add new test function
echo "Test N: Your test description"
if [[ your_test_condition ]]; then
    pass_test "Test passed successfully"
else
    fail_test "Test failed because..."
fi
echo ""
```

## File Structure

```
.
├── pyproject.toml                    # Ruff configuration
├── .bandit                           # Bandit configuration
├── .shellcheckrc                     # ShellCheck configuration
├── run_checks.sh                     # Run all checks
├── test_exports.sh                   # Test harness
├── lint_python.sh                    # Python linting
├── run_bandit.sh                     # Bandit security scanner
├── run_shellcheck.sh                 # ShellCheck linter
├── security_tests.sh                 # Security fuzzing tests
├── .github/workflows/security.yml    # CI/CD security workflow
├── TESTING.md                        # This file
└── export_*.sh                       # Scripts being tested
```

## Best Practices

1. **Run before commit:** Always run `./run_checks.sh` before committing
2. **Fix warnings:** Address linting warnings, not just errors
3. **Test with real data:** Manually test exports on actual clusters when possible
4. **Keep tests fast:** Tests should complete in < 30 seconds
5. **Document changes:** Update TESTING.md if adding new test types

## Future Enhancements

Potential improvements:

- [ ] Unit tests for Python functions
- [ ] Integration tests with mock scheduler data
- [ ] Performance benchmarks
- [ ] Code coverage reporting
- [x] Automated security scanning (✓ Completed: Bandit, ShellCheck, Snyk)
- [ ] Docker-based testing environment
- [ ] Multi-scheduler CI testing

---

**Last updated:** 2026-02-12
