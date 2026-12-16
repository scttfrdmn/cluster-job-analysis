#!/bin/bash
#
# Python Linting for Scheduler Export Scripts
#
# All Python lives in lib/ (run by the shell scripts through lib/sje.py), plus
# standardize_cluster_config.py and the unit tests. This runs ruff on all of it,
# and fails if a shell script embeds Python again.
#

set -euo pipefail

cd "$(dirname "${BASH_SOURCE[0]}")"

echo "================================================================"
echo "Python Code Linting - Scheduler Data Export"
echo "================================================================"
echo ""

if ! command -v ruff &> /dev/null; then
    echo "ERROR: ruff is not installed"
    echo ""
    echo "Install with:"
    echo "  pip install ruff"
    echo "  # or"
    echo "  pipx install ruff"
    echo ""
    exit 1
fi

echo "✓ Found ruff: $(ruff --version)"
echo ""

# Python belongs in lib/sjexport, where it can be linted, scanned and unit
# tested, and where it always runs isolated (python3 -I).
EMBEDDED=$(grep -lE '^[[:space:]]*python3[^#]*<<' ./*.sh lib/*.sh 2>/dev/null || true)
if [[ -n "${EMBEDDED}" ]]; then
    echo "ERROR: these scripts embed Python; move it to lib/sjexport:" >&2
    while IFS= read -r line; do echo "  ${line}"; done <<< "${EMBEDDED}" >&2
    exit 1
fi

TARGETS=(lib standardize_cluster_config.py)
if [[ -d tests/unit ]]; then
    TARGETS+=(tests/unit)
fi
if [[ -d tests/bench ]]; then
    TARGETS+=(tests/bench)
fi

FILES=$(find "${TARGETS[@]}" -name '*.py' | wc -l | tr -d ' ')
echo "Linting ${FILES} Python files in: ${TARGETS[*]}"
echo ""

if ruff check --config pyproject.toml "${TARGETS[@]}"; then
    echo ""
    echo "================================================================"
    echo "✓ ALL CHECKS PASSED"
    echo "================================================================"
    echo ""
    echo "No linting errors found in ${FILES} Python files!"
    exit 0
fi

echo ""
echo "================================================================"
echo "✗ LINTING ERRORS FOUND"
echo "================================================================"
echo ""
echo "To fix issues automatically where possible:"
echo "  ruff check --fix ${TARGETS[*]}"
exit 1
