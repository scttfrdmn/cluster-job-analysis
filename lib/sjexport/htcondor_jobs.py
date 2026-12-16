"""HTCondor job history: parse condor_history output into the standard job CSV."""

import csv
import os
import sys
from datetime import datetime

from sjexport.common import debug_record, field_coverage_summary

VERBOSE = os.environ.get('VERBOSE', '0') == '1'
DEBUG   = os.environ.get('DEBUG',   '0') == '1'

FIELDNAMES = [
    'scheduler', 'scheduler_version',
    'user', 'group', 'account', 'job_id', 'job_name', 'queue',
    'cpus_req', 'mem_req', 'gpu_req', 'nodes', 'nodelist', 'submit_time',
    'start_time', 'end_time', 'exit_status', 'status', 'mem_used',
    'cpu_time_used', 'walltime_used', 'priority'
]

# HTCondor JobStatus codes
JOB_STATUS_NAMES = {
    '1': 'IDLE',
    '2': 'RUNNING',
    '3': 'REMOVED',
    '4': 'COMPLETED',
    '5': 'HELD',
    '6': 'TRANSFERRING',
    '7': 'SUSPENDED'
}


def parse_history_line(header, line):
    """Turn one tab-separated condor_history line into {attribute: value}.

    Returns None for a blank line or one whose field count doesn't match
    the header.
    """
    line = line.strip()
    if not line:
        return None

    values = line.split('\t')
    if len(values) != len(header):
        return None

    # condor_history prints 'undefined' for attributes a job doesn't
    # have. Treat it as not reported, so it never lands in a column (#25).
    return {k: ('' if v == 'undefined' else v) for k, v in zip(header, values)}


def parse_condor_history(lines):
    """Yield one {attribute: value} dict per job from condor_history -af:ht output."""
    lines = iter(lines)
    # First line is header
    header = next(lines, '').strip().split('\t')
    for line in lines:
        rec = parse_history_line(header, line)
        if rec is not None:
            yield rec


def condor_time(ts_str):
    """Convert an HTCondor epoch timestamp to local 'YYYY-MM-DD HH:MM:SS', or ''.

    CompletionDate == 0 means the job hasn't completed; treat as empty.
    """
    if not ts_str or ts_str in ('undefined', '0', ''):
        return ''
    try:
        ts = int(float(ts_str))
        if ts <= 0:
            return ''
        dt = datetime.fromtimestamp(ts)
        return dt.strftime('%Y-%m-%d %H:%M:%S')
    except (TypeError, ValueError, OverflowError, OSError):
        return ''


def job_status_name(status_code):
    """
    Convert HTCondor JobStatus code to human-readable string.
    1=Idle, 2=Running, 3=Removed, 4=Completed, 5=Held, 6=Transferring, 7=Suspended
    """
    return JOB_STATUS_NAMES.get(status_code, status_code)


def accounting_group(rec):
    """Return (account, group) from the job's accounting group attributes."""
    # AccountingGroup (format "group.user") is more reliable for group extraction.
    # Fall back to AcctGroup if AccountingGroup is absent or lacks a dot.
    acct_group = rec.get('AccountingGroup', rec.get('AcctGroup', ''))
    group = ''
    if acct_group and '.' in acct_group:
        group = acct_group.split('.')[0]
    elif rec.get('AcctGroup', '') and '.' not in rec.get('AcctGroup', ''):
        group = rec.get('AcctGroup', '')
    return acct_group, group


def remote_hostname(last_remote_host):
    """Extract the hostname from LastRemoteHost ("slot1@hostname.domain").

    Note: for multi-slot jobs, HTCondor history only records the last host
    """
    nodelist = last_remote_host
    if '@' in nodelist:
        nodelist = nodelist.split('@')[1].split(':')[0]
    return nodelist


def cpu_time_used(rec):
    """Total CPU seconds (system + user) used by the job, or ''."""
    # CPU time used - use cumulative fields to handle job restarts correctly
    # CumulativeRemoteSysCpu/UserCpu accumulate across all executions
    # RemoteSysCpu/UserCpu only reflect the last execution
    cpu_time = ''
    cum_sys = rec.get('CumulativeRemoteSysCpu', '')
    cum_user = rec.get('CumulativeRemoteUserCpu', '')
    if cum_sys and cum_sys not in ('undefined', '0') and cum_user and cum_user not in ('undefined',):
        try:
            cpu_seconds = float(cum_sys) + float(cum_user)
            cpu_time = str(int(cpu_seconds))
        except (TypeError, ValueError, OverflowError, OSError):
            pass  # not a number or time: leave the field blank
    if not cpu_time:
        # Fall back to non-cumulative (equivalent when NumJobStarts == 1)
        sys_cpu = rec.get('RemoteSysCpu', '0')
        user_cpu = rec.get('RemoteUserCpu', '0')
        try:
            cpu_seconds = float(sys_cpu) + float(user_cpu)
            cpu_time = str(int(cpu_seconds))
        except (TypeError, ValueError, OverflowError, OSError):
            pass  # not a number or time: leave the field blank
    return cpu_time


def walltime_used(rec):
    """Wall-clock seconds the job ran, or ''."""
    # Walltime used - prefer RemoteWallClockTime (cumulative across all restarts)
    # CompletionDate - JobStartDate only covers the last execution
    walltime = ''
    remote_wall = rec.get('RemoteWallClockTime', '')
    if remote_wall and remote_wall not in ('undefined', '0'):
        try:
            walltime = str(int(float(remote_wall)))
        except (TypeError, ValueError, OverflowError, OSError):
            pass  # not a number or time: leave the field blank
    if not walltime:
        # Fall back to last-execution duration
        try:
            start_ts = int(float(rec.get('JobStartDate', '0')))
            end_ts = int(float(rec.get('CompletionDate', '0')))
            if start_ts > 0 and end_ts > 0:
                walltime = str(end_ts - start_ts)
        except (TypeError, ValueError, OverflowError, OSError):
            pass  # not a number or time: leave the field blank
    return walltime


def job_output_row(rec, scheduler, scheduler_version):
    """Build the CSV row for one job from parse_history_line()."""
    account, group = accounting_group(rec)

    # GPU requests — RequestGPUs field (HTCondor 8.9+); undefined on older versions
    gpu_req = rec.get('RequestGPUs', '')
    if gpu_req in ('undefined', ''):
        gpu_req = ''

    return {
        'scheduler': scheduler,
        'scheduler_version': scheduler_version,
        'user': rec.get('Owner', ''),
        'group': group,
        'account': account,
        'job_id': f"{rec.get('ClusterId', '')}.{rec.get('ProcId', '')}",
        'job_name': '',  # HTCondor doesn't have job name in history by default
        'queue': '',  # HTCondor doesn't use queues in same way
        'cpus_req': rec.get('RequestCpus', ''),
        'mem_req': rec.get('RequestMemory', ''),  # In MB
        'gpu_req': gpu_req,
        'nodes': '',  # not recorded in condor_history; blank, not assumed (#25)
        'nodelist': remote_hostname(rec.get('LastRemoteHost', '')),
        'submit_time': condor_time(rec.get('QDate', '')),
        'start_time': condor_time(rec.get('JobStartDate', '')),
        'end_time': condor_time(rec.get('CompletionDate', '')),
        'exit_status': rec.get('ExitCode', ''),
        'status': job_status_name(rec.get('JobStatus', '')),
        # MemoryUsage is in MB (HTCondor ClassAd standard unit)
        'mem_used': rec.get('MemoryUsage', ''),
        'cpu_time_used': cpu_time_used(rec),
        'walltime_used': walltime_used(rec),
        'priority': rec.get('JobPrio', ''),
    }


if __name__ == '__main__':
    scheduler = sys.argv[3] if len(sys.argv) > 3 else 'htcondor'
    scheduler_version = sys.argv[4] if len(sys.argv) > 4 else 'unknown'

    # Read condor_history tab-separated output
    records = []

    with open(sys.argv[1]) as f:
        for rec in parse_condor_history(f):
            record = job_output_row(rec, scheduler, scheduler_version)
            if DEBUG:
                # Every column but the scheduler ones
                debug_record(scheduler, record['job_id'], record, FIELDNAMES[2:])
            records.append(record)

    print(f"Parsed {len(records)} job records", file=sys.stderr)

    # Write CSV
    field_coverage_summary(records, FIELDNAMES)

    with open(sys.argv[2], 'w', newline='') as csvfile:
        writer = csv.DictWriter(csvfile, fieldnames=FIELDNAMES)
        writer.writeheader()
        writer.writerows(records)

    print(f"Wrote {len(records)} records to {sys.argv[2]}", file=sys.stderr)
