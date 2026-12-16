#!/bin/bash
#
# Run All Quality Checks
#
# Runs tests and linting for the scheduler export scripts
#

set -euo pipefail

echo "================================================================"
echo "Quality Checks - Scheduler Data Export"
echo "================================================================"
echo ""

CHECKS_PASSED=0
CHECKS_FAILED=0

# Run unit/integration tests (bats)
echo "Step 1: Running bats tests..."
echo "================================================================"
echo ""

if command -v bats &> /dev/null; then
    if bats tests/; then
        echo ""
        echo "✓ bats tests passed"
        CHECKS_PASSED=$((CHECKS_PASSED + 1))
    else
        echo ""
        echo "✗ bats tests failed"
        CHECKS_FAILED=$((CHECKS_FAILED + 1))
    fi
else
    echo "⊘ Skipping bats unit tests (not installed)"
    echo ""
    echo "To install bats:"
    echo "  brew install bats-core        # macOS"
    echo "  apt-get install bats          # Ubuntu/Debian"
    echo "  npm install -g bats           # via npm"
    echo ""
fi

echo ""
echo ""

# Run Python unit tests (standard library unittest)
echo "Step 2: Running Python unit tests..."
echo "================================================================"
echo ""

if ./run_unit_tests.sh; then
    echo ""
    echo "✓ Python unit tests passed"
    CHECKS_PASSED=$((CHECKS_PASSED + 1))
else
    echo ""
    echo "✗ Python unit tests failed"
    CHECKS_FAILED=$((CHECKS_FAILED + 1))
fi

echo ""
echo ""

# Run legacy test harness
echo "Step 3: Running test harness..."
echo "================================================================"
echo ""

if ./test_exports.sh; then
    echo ""
    echo "✓ Tests passed"
    CHECKS_PASSED=$((CHECKS_PASSED + 1))
else
    echo ""
    echo "✗ Tests failed"
    CHECKS_FAILED=$((CHECKS_FAILED + 1))
fi

echo ""
echo ""

# Run security fuzzing tests
echo "Step 4: Running security tests..."
echo "================================================================"
echo ""

if ./security_tests.sh; then
    echo ""
    echo "✓ Security tests passed"
    CHECKS_PASSED=$((CHECKS_PASSED + 1))
else
    echo ""
    echo "✗ Security tests failed"
    CHECKS_FAILED=$((CHECKS_FAILED + 1))
fi

echo ""
echo ""

# Run Python linting (optional - only if ruff is installed)
echo "Step 5: Running Python linter..."
echo "================================================================"
echo ""

if command -v ruff &> /dev/null; then
    if ./lint_python.sh; then
        echo ""
        echo "✓ Linting passed"
        CHECKS_PASSED=$((CHECKS_PASSED + 1))
    else
        echo ""
        echo "✗ Linting failed"
        CHECKS_FAILED=$((CHECKS_FAILED + 1))
    fi
else
    echo "⊘ Skipping linting (ruff not installed)"
    echo ""
    echo "To install ruff:"
    echo "  pip install ruff"
    echo "  # or"
    echo "  pipx install ruff"
    echo ""
fi

echo ""
echo ""

# Run Bandit Python security scanner (optional)
echo "Step 6: Running Bandit security scanner..."
echo "================================================================"
echo ""

if command -v bandit &> /dev/null; then
    if ./run_bandit.sh; then
        echo ""
        echo "✓ Bandit security scan passed"
        CHECKS_PASSED=$((CHECKS_PASSED + 1))
    else
        echo ""
        echo "✗ Bandit security scan failed"
        CHECKS_FAILED=$((CHECKS_FAILED + 1))
    fi
else
    echo "⊘ Skipping Bandit (not installed)"
    echo ""
    echo "To install Bandit:"
    echo "  pip install bandit"
    echo ""
fi

echo ""
echo ""

# Run ShellCheck bash linter (optional)
echo "Step 7: Running ShellCheck linter..."
echo "================================================================"
echo ""

if command -v shellcheck &> /dev/null; then
    if ./run_shellcheck.sh; then
        echo ""
        echo "✓ ShellCheck passed"
        CHECKS_PASSED=$((CHECKS_PASSED + 1))
    else
        echo ""
        echo "✗ ShellCheck failed"
        CHECKS_FAILED=$((CHECKS_FAILED + 1))
    fi
else
    echo "⊘ Skipping ShellCheck (not installed)"
    echo ""
    echo "To install ShellCheck:"
    echo "  # macOS"
    echo "  brew install shellcheck"
    echo ""
    echo "  # Ubuntu/Debian"
    echo "  apt-get install shellcheck"
    echo ""
fi

echo ""
echo "================================================================"
echo "FINAL SUMMARY"
echo "================================================================"
echo ""
echo "Checks passed: ${CHECKS_PASSED}"
echo "Checks failed: ${CHECKS_FAILED}"
echo ""

if [[ "${CHECKS_FAILED}" -eq 0 ]]; then
    echo "✓ ALL QUALITY CHECKS PASSED"
    exit 0
else
    echo "✗ SOME CHECKS FAILED"
    echo ""
    echo "Please fix the issues above before committing."
    exit 1
fi
