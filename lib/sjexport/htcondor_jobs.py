"""HTCondor job history: parse condor_history output into the standard job CSV."""

import csv
import os
import sys
from datetime import datetime

from sjexport.common import FieldCoverage, debug_record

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
    the header. Only the line ending is removed: an empty first or last
    value leaves a tab at the edge of the line.
    """
    line = line.rstrip('\r\n')
    if not line.strip():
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
    """Return (account, group) from the job's accounting group attributes.

    HTCondor sets AcctGroup to the group ("group_physics", or
    "group_physics.theory" for a subgroup) and AccountingGroup to the group
    and user ("group_physics.alice"). Older submit files set only
    AccountingGroup. The account is AccountingGroup, else AcctGroup; the group
    is AcctGroup, else AccountingGroup without its last (user) part.
    """
    full = rec.get('AccountingGroup', '')
    acct_group = rec.get('AcctGroup', '')
    account = full or acct_group
    if acct_group:
        group = acct_group
    elif '.' in full:
        group = full.rsplit('.', 1)[0]
    else:
        group = ''
    return account, group


def remote_hostname(last_remote_host):
    """Extract the hostname from LastRemoteHost ("slot1@hostname.domain").

    Note: for multi-slot jobs, HTCondor history only records the last host
    """
    nodelist = last_remote_host
    if '@' in nodelist:
        nodelist = nodelist.split('@')[1].split(':')[0]
    return nodelist


def cpu_seconds(rec, sys_attr, user_attr):
    """System plus user CPU seconds from two attributes, or None if either isn't a number."""
    try:
        return float(rec.get(sys_attr, '')) + float(rec.get(user_attr, ''))
    except (TypeError, ValueError, OverflowError):
        return None


def cpu_time_used(rec):
    """Total CPU seconds (system + user) used by the job, or ''.

    CumulativeRemote*Cpu add up every run of a restarted job; Remote*Cpu
    cover only the last. The larger is used, since a pool that doesn't keep
    the cumulative attributes leaves them at 0.
    """
    totals = [t for t in (cpu_seconds(rec, 'CumulativeRemoteSysCpu', 'CumulativeRemoteUserCpu'),
                          cpu_seconds(rec, 'RemoteSysCpu', 'RemoteUserCpu')) if t is not None]
    return str(int(max(totals))) if totals else ''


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

    # Read condor_history tab-separated output, writing each job as it is read
    coverage = FieldCoverage(FIELDNAMES)
    with open(sys.argv[1]) as f, open(sys.argv[2], 'w', newline='') as csvfile:
        writer = csv.DictWriter(csvfile, fieldnames=FIELDNAMES)
        writer.writeheader()
        for rec in parse_condor_history(f):
            record = job_output_row(rec, scheduler, scheduler_version)
            if DEBUG:
                # Every column but the scheduler ones
                debug_record(scheduler, record['job_id'], record, FIELDNAMES[2:])
            writer.writerow(record)
            coverage.add(record)

    print(f"Parsed {coverage.records} job records", file=sys.stderr)
    coverage.report()
    print(f"Wrote {coverage.records} records to {sys.argv[2]}", file=sys.stderr)
