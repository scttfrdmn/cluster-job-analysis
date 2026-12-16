#!/bin/bash
#
# Measure how much of the Python in lib/ the tests run: the unit tests in
# tests/unit, plus every module the bats suite runs through lib/sje.py.
# Fails if coverage is below COVERAGE_FAIL_UNDER percent (default 90).
#
# Needs coverage.py for the python3 on PATH (pip install coverage). The
# exporters themselves need only the standard library.
#
# Usage: ./run_coverage.sh [--html]
#   --html   also write an HTML report to coverage_html/
#
# Bash coverage: if kcov is installed, set KCOV=1 to also measure the shell
# scripts while the bats suite runs (report in coverage_bash/).
#

set -euo pipefail

REPO_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
cd "${REPO_DIR}"

FAIL_UNDER="${COVERAGE_FAIL_UNDER:-90}"

if ! python3 -I -c 'import coverage' 2>/dev/null; then
    echo "ERROR: the Python coverage package is not installed for $(command -v python3)" >&2
    echo "Install it with: pip install coverage" >&2
    exit 1
fi
if ! command -v bats &> /dev/null; then
    echo "ERROR: bats is not installed" >&2
    exit 1
fi

# lib/sje.py starts coverage in each subprocess when COVERAGE_PROCESS_START is
# set. COVERAGE_FILE is absolute because the bats tests run in temp directories.
export COVERAGE_PROCESS_START="${REPO_DIR}/.coveragerc"
export COVERAGE_FILE="${REPO_DIR}/.coverage"

python3 -I -m coverage erase

echo "Running unit tests under coverage..."
PYTHONPATH="${REPO_DIR}/lib" python3 -B -m coverage run --rcfile=.coveragerc \
    -m unittest discover -s tests/unit -t tests/unit

echo ""
echo "Running bats suite under coverage..."
if [[ "${KCOV:-0}" == "1" ]] && command -v kcov &> /dev/null; then
    kcov --include-path="${REPO_DIR}" --exclude-path="${REPO_DIR}/tests,${REPO_DIR}/lib/sjexport" \
        "${REPO_DIR}/coverage_bash" bats tests/
    echo "Bash coverage report: coverage_bash/index.html"
else
    bats tests/
fi

echo ""
python3 -I -m coverage combine --rcfile=.coveragerc -q

# In GitHub Actions, also put the table on the run's summary page
if [[ -n "${GITHUB_STEP_SUMMARY:-}" ]]; then
    {
        echo "### Python coverage"
        echo ""
        python3 -I -m coverage report --rcfile=.coveragerc --format=markdown
    } >> "${GITHUB_STEP_SUMMARY}"
fi

STATUS=0
python3 -I -m coverage report --rcfile=.coveragerc --fail-under="${FAIL_UNDER}" || STATUS=$?

if [[ "${1:-}" == "--html" ]]; then
    python3 -I -m coverage html --rcfile=.coveragerc -d coverage_html
    echo "HTML report: coverage_html/index.html"
fi

if [[ "${STATUS}" -ne 0 ]]; then
    echo "FAIL: coverage is below ${FAIL_UNDER}%" >&2
fi
exit "${STATUS}"
