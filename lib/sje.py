#!/usr/bin/env python3
"""Run one scheduler-job-export module: sje.py <module> [args...].

The shell scripts call this as `python3 -I lib/sje.py <module> ...`. Isolated
mode (-I) keeps the working directory, PYTHONPATH and the user site directory
off sys.path, so only this directory is added, explicitly.
"""
import os
import runpy
import sys

MODULES = (
    'anonymize',
    'bundle_lsf_config', 'bundle_pbs_config', 'bundle_uge_config',
    'export_state',
    'htcondor_jobs',
    'lsf_config', 'lsf_config_summary', 'lsf_jobs', 'lsf_jobs_basic',
    'output_format',
    'pbs_config', 'pbs_config_summary', 'pbs_jobs', 'pbs_jobs_basic',
    'slurm_config', 'slurm_config_summary', 'slurm_jobs',
    'su',
    'uge_config', 'uge_config_summary', 'uge_jobs', 'uge_jobs_basic',
)


def main():
    if len(sys.argv) < 2 or sys.argv[1] not in MODULES:
        print(f"usage: {os.path.basename(sys.argv[0])} <module> [args...]\n"
              f"modules: {', '.join(MODULES)}", file=sys.stderr)
        return 2
    here = os.path.dirname(os.path.realpath(__file__))
    sys.path.insert(0, here)
    if os.environ.get('COVERAGE_PROCESS_START'):
        # Test runs only: measure coverage in this subprocess too.
        try:
            import coverage
            coverage.process_startup()
        except ImportError:
            pass
    name = sys.argv[1]
    sys.argv = [os.path.join(here, 'sjexport', name + '.py')] + sys.argv[2:]
    runpy.run_module('sjexport.' + name, run_name='__main__', alter_sys=True)
    return 0


if __name__ == '__main__':
    sys.exit(main())
