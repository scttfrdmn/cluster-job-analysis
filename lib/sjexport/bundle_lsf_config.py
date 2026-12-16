"""Cluster config bundle: parse bhosts -w (and lshosts -w) output into a host CSV."""

import csv
import os
import sys


def read_table(path):
    """Read whitespace-separated bhosts/lshosts output into dicts by header name."""
    rows = []
    with open(path) as f:
        header = f.readline().split()
        for line in f:
            parts = line.split()
            if parts:
                rows.append(dict(zip(header, parts)))
    return rows


if __name__ == '__main__':
    # CPU counts come from lshosts. bhosts' MAX is the job slot limit, not a CPU
    # count, so it goes in max_jobs.
    ncpus = {}
    if len(sys.argv) > 3 and os.path.exists(sys.argv[3]):
        for row in read_table(sys.argv[3]):
            ncpus[row.get('HOST_NAME', '')] = row.get('ncpus', '')

    hosts = []
    for row in read_table(sys.argv[1]):
        name = row.get('HOST_NAME', '')
        max_jobs = row.get('MAX', '')
        hosts.append({
            'hostname': name,
            'status': row.get('STATUS', ''),
            'cpus': ncpus.get(name, ''),
            'max_jobs': '' if max_jobs == '-' else max_jobs,
        })

    # Write CSV
    with open(sys.argv[2], 'w', newline='') as f:
        fieldnames = ['hostname', 'status', 'cpus', 'max_jobs']
        writer = csv.DictWriter(f, fieldnames=fieldnames)
        writer.writeheader()
        writer.writerows(hosts)

    print(f"Exported {len(hosts)} hosts", file=sys.stderr)
