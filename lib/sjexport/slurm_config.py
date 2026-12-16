"""SLURM cluster configuration: turn sinfo -N output into a node CSV.

The exporter runs sinfo -N --noheader -o "%N|%c|%m|%G|%P|%T|%C". The fields
are split on "|" because %G holds commas when a node has more than one GRES
("gpu:a100:4,shard:8"). sinfo -N prints a node once for each partition it
is in, so the CSV has one row per node and partition.
"""

import csv
import sys

FIELDNAMES = ['NodeName', 'CPUs', 'Memory', 'Gres', 'Partition', 'State', 'CPUAllocation']


def parse_sinfo(lines):
    """Yield one {column: value} dict per sinfo line; lines with the wrong field count are skipped."""
    for raw in lines:
        line = raw.rstrip('\r\n')
        if not line.strip():
            continue
        values = [v.strip() for v in line.split('|')]
        if len(values) == len(FIELDNAMES):
            yield dict(zip(FIELDNAMES, values))


if __name__ == '__main__':
    with open(sys.argv[1]) as f:
        rows = list(parse_sinfo(f))
    with open(sys.argv[2], 'w', newline='') as csvfile:
        writer = csv.DictWriter(csvfile, fieldnames=FIELDNAMES)
        writer.writeheader()
        writer.writerows(rows)
    print(f"Wrote {len(rows)} node/partition rows to {sys.argv[2]}", file=sys.stderr)
