"""LSF job history, basic exporter: parse bhist -l output into a job CSV."""

import csv
import sys

from sjexport.lsf_jobs import parse_bhist_records, range_end

FIELDNAMES = [
    'user', 'group', 'account', 'job_id', 'job_name', 'queue',
    'cpus', 'mem_req', 'nodes', 'nodelist', 'submit_time',
    'start_time', 'end_time', 'mem_used', 'exit_status', 'status'
]


def job_output_row(rec):
    """Turn a record from lsf_jobs.parse_bhist_records into a row with every column in FIELDNAMES.

    Values bhist didn't report stay blank (#25).
    """
    row = {k: rec.get(k, '') for k in FIELDNAMES}
    row['cpus'] = rec.get('cpus_req', '')
    return row


if __name__ == '__main__':
    ref = range_end(sys.argv[3] if len(sys.argv) > 3 else None)
    with open(sys.argv[1]) as f:
        records = parse_bhist_records(f, ref)

    with open(sys.argv[2], 'w', newline='') as csvfile:
        writer = csv.DictWriter(csvfile, fieldnames=FIELDNAMES)
        writer.writeheader()
        for rec in records:
            writer.writerow(job_output_row(rec))

    print(f"Parsed {len(records)} job records", file=sys.stderr)
