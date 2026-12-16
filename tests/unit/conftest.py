"""Let pytest import sjexport from lib/, as run_unit_tests.sh does for unittest."""
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', '..', 'lib'))
