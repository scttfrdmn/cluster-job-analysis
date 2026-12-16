#!/bin/bash
#
# Run ShellCheck Bash Security Linter
#
# Scans all bash scripts for security issues and best practice violations.
#

set -euo pipefail

echo "================================================================"
echo "ShellCheck Bash Security Linter"
echo "================================================================"
echo ""

# Check if shellcheck is installed
if ! command -v shellcheck &> /dev/null; then
    echo "ERROR: shellcheck is not installed"
    echo ""
    echo "Install with:"
    echo "  # macOS"
    echo "  brew install shellcheck"
    echo ""
    echo "  # Ubuntu/Debian"
    echo "  apt-get install shellcheck"
    echo ""
    echo "  # Or download from: https://www.shellcheck.net/"
    echo ""
    exit 1
fi

echo "✓ Found shellcheck: $(shellcheck --version | head -2 | tail -1)"
echo ""

# Find all bash scripts: *.sh, the bats helpers and the Docker mocks. Use the
# files git tracks when there is a checkout, so scratch files don't count.
cd "$(dirname "${BASH_SOURCE[0]}")"
echo "Finding bash scripts..."
SCRIPTS=()
if git rev-parse --is-inside-work-tree &> /dev/null; then
    while IFS= read -r script; do
        SCRIPTS+=("${script}")
    done < <(git ls-files '*.sh' '*.bash' 'tests/docker/mock-bin/*/*')
else
    while IFS= read -r script; do
        SCRIPTS+=("${script}")
    done < <(find . \( -name '*.sh' -o -name '*.bash' -o -path './tests/docker/mock-bin/*/*' \) -type f \
        -not -path './.git/*' -not -path './venv/*' -not -path './.venv/*' | sort)
fi

if [[ "${#SCRIPTS[@]}" -eq 0 ]]; then
    echo "No bash scripts found"
    exit 0
fi

echo "Found ${#SCRIPTS[@]} bash scripts"
echo ""
echo "Running ShellCheck..."
echo ""

# Every finding counts, style notes included (.shellcheckrc enables all checks
# and lists the few that are disabled, with reasons). -x follows the files a
# script sources, so functions from lib/common.sh are known.
FAILED=()
for script in "${SCRIPTS[@]}"; do
    if ! shellcheck -x "${script}"; then
        FAILED+=("${script}")
    fi
done

echo "================================================================"
echo "ShellCheck Results"
echo "================================================================"
echo ""
echo "Scripts checked: ${#SCRIPTS[@]}"
echo "Passed: $(( ${#SCRIPTS[@]} - ${#FAILED[@]} ))"
echo "With findings: ${#FAILED[@]}"
echo ""

if [[ "${#FAILED[@]}" -eq 0 ]]; then
    echo "✓ All scripts passed ShellCheck"
    exit 0
else
    for script in "${FAILED[@]}"; do
        echo "  ${script}"
    done
    echo "✗ Some scripts have ShellCheck findings"
    exit 1
fi
