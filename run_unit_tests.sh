#!/bin/bash
#
# Run the Python unit tests in tests/unit with the standard library's unittest.
# pytest finds the same tests (tests/unit/conftest.py sets up the path), but
# isn't needed.
#
# Usage: ./run_unit_tests.sh [unittest args, e.g. -v]
#

set -euo pipefail

REPO_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
cd "${REPO_DIR}"

# -B: no __pycache__ in the checkout. The tests import sjexport from lib/.
PYTHONPATH="${REPO_DIR}/lib" python3 -B -m unittest discover -s tests/unit -t tests/unit "$@"
