#!/bin/bash
#
# Python Linting for Scheduler Export Scripts
#
# This script extracts embedded Python code from bash scripts and runs linting.
#

set -euo pipefail

echo "================================================================"
echo "Python Code Linting - Scheduler Data Export"
echo "================================================================"
echo ""

# Check if ruff is installed
if ! command -v ruff &> /dev/null; then
    echo "ERROR: ruff is not installed"
    echo ""
    echo "Install with:"
    echo "  pip install ruff"
    echo "  # or"
    echo "  pip3 install ruff"
    echo "  # or"
    echo "  pipx install ruff"
    echo ""
    exit 1
fi

echo "✓ Found ruff: $(ruff --version)"
echo ""

# Create temp directory for extracted Python code
TEMP_DIR=$(mktemp -d)
trap 'rm -rf "$TEMP_DIR"' EXIT

echo "Extracting Python code from bash scripts..."
echo ""

# Counter for scripts processed
SCRIPTS_FOUND=0
PYTHON_BLOCKS=0
LINT_ERRORS=0

# Extract every embedded Python heredoc from a bash script.
# Matches both forms used in this repo:
#   python3 << 'PYTHON_EOF'
#   python3 - "arg1" "arg2" << 'PYTHON_EOF'
# and ends each block at a line holding only PYTHON_EOF.
extract_python() {
    local bash_script="$1"
    local output_dir="$2"
    local name
    name=$(basename "${bash_script}" .sh)

    awk -v dir="${output_dir}" -v name="${name}" '
        /python3( +-[^<]*)? *<< *["\047]?PYTHON_EOF["\047]? *$/ {
            n++; out = sprintf("%s/%s_block%d.py", dir, name, n); inblock = 1; next
        }
        inblock && /^PYTHON_EOF *$/ { inblock = 0; close(out); next }
        inblock { print > out }
        END { if (inblock) { exit 2 } }
    ' "${bash_script}"
}

# Process all export scripts
for script in export_*.sh anonymize_cluster_data.sh; do
    if [[ ! -f "${script}" ]]; then
        continue
    fi

    echo "Processing: ${script}"
    SCRIPTS_FOUND=$((SCRIPTS_FOUND + 1))

    # shellcheck disable=SC2310  # the failure is handled right here
    if ! extract_python "${script}" "${TEMP_DIR}"; then
        echo "ERROR: unterminated PYTHON_EOF block in ${script}" >&2
        exit 1
    fi
    for block in "${TEMP_DIR}/$(basename "${script}" .sh)"_block*.py; do
        [[ -e "${block}" ]] || continue
        echo "  ├─ $(basename "${block}")"
        PYTHON_BLOCKS=$((PYTHON_BLOCKS + 1))
    done
    echo ""
done

# Also check standalone Python files
if [[ -f "standardize_cluster_config.py" ]]; then
    echo "Processing: standardize_cluster_config.py (standalone)"
    cp standardize_cluster_config.py "${TEMP_DIR}/"
    PYTHON_BLOCKS=$((PYTHON_BLOCKS + 1))
    echo "  └─ Copied standalone Python file"
    echo ""
fi

echo "================================================================"
echo "EXTRACTION COMPLETE"
echo "================================================================"
echo ""
echo "Bash scripts processed: ${SCRIPTS_FOUND}"
echo "Python blocks extracted: ${PYTHON_BLOCKS}"
echo ""

if [[ "${PYTHON_BLOCKS}" -eq 0 ]]; then
    echo "WARNING: No Python code found to lint!"
    exit 0
fi

echo "================================================================"
echo "RUNNING LINTER"
echo "================================================================"
echo ""

# Run ruff on extracted Python files
if ruff check "${TEMP_DIR}" --config pyproject.toml; then
    echo ""
    echo "================================================================"
    echo "✓ ALL CHECKS PASSED"
    echo "================================================================"
    echo ""
    echo "No linting errors found in ${PYTHON_BLOCKS} Python code blocks!"
    exit 0
else
    LINT_ERRORS=$?
    echo ""
    echo "================================================================"
    echo "✗ LINTING ERRORS FOUND"
    echo "================================================================"
    echo ""
    echo "Found issues in extracted Python code."
    echo ""
    echo "To see detailed output, extracted files are in: ${TEMP_DIR}"
    echo "(They will be deleted when this script exits)"
    echo ""
    echo "To fix issues automatically where possible:"
    echo "  ruff check ${TEMP_DIR} --fix"
    echo ""
    exit "${LINT_ERRORS}"
fi
