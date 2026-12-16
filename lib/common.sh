#!/bin/bash
#
# Shared shell helpers for the scheduler-job-export scripts.
# Source it from a script: source "${SCRIPT_DIR}/lib/common.sh"
#

# This directory, wherever the scripts were installed
SJE_LIB="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"

# Run a module from lib/sjexport: sje_python <module> [args...]
# Isolated mode (-I) keeps the working directory, PYTHONPATH and the user site
# directory off sys.path, so a planted csv.py can't replace the standard library.
# -B writes no __pycache__, which under sudo would be owned by root.
sje_python() {
    python3 -I -B "${SJE_LIB}/sje.py" "$@"
}
