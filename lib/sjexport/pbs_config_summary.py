"""PBS cluster configuration: summarize the node CSV."""

import csv
import sys


def count_by(nodes, column):
    """{value: number of nodes}, blank values counted as 'not reported'."""
    counts = {}
    for node in nodes:
        value = node.get(column) or 'not reported'
        counts[value] = counts.get(value, 0) + 1
    return counts


def whole(value):
    """A non-negative whole number from a CSV cell, or None."""
    return int(value) if (value or '').isdigit() else None


def summary_lines(nodes):
    """The summary report for the node rows, as a list of lines."""
    out = ['', f"Total Nodes: {len(nodes)}", '']
    if not nodes:
        return out + ['=' * 80]

    out.append("Nodes by State:")
    for state, count in sorted(count_by(nodes, 'state_simplified').items()):
        out.append(f"  {state:15s}: {count:4d} nodes ({count / len(nodes) * 100:5.1f}%)")
    out.append('')

    cpu_counts = {}
    for node in nodes:
        cpus = whole(node.get('cpus'))
        if cpus is not None:
            cpu_counts[cpus] = cpu_counts.get(cpus, 0) + 1
    out.append(f"Total CPUs: {sum(c * n for c, n in cpu_counts.items()):,}")
    out.append('')
    if cpu_counts:
        out.append("CPUs per Node Distribution:")
        for cpus in sorted(cpu_counts):
            count = cpu_counts[cpus]
            out.append(f"  {cpus:3d} CPUs: {count:4d} nodes = {cpus * count:,} total CPUs")
        out.append('')

    memory = [whole(n.get('memory_mb')) for n in nodes]
    memory = [m for m in memory if m]
    if memory:
        out.append(f"Total Memory: {sum(memory) / 1024 / 1024:.1f} TB "
                   f"({len(memory)} nodes with memory info)")
        out.append('')

    out.append("Node Types:")
    for ntype, count in sorted(count_by(nodes, 'node_type').items()):
        out.append(f"  {ntype:10s}: {count:4d} nodes ({count / len(nodes) * 100:5.1f}%)")

    gpus = [whole(n.get('gpus')) for n in nodes]
    gpus = [g for g in gpus if g]
    if gpus:
        out += ['', "GPU Details:", f"  GPU Nodes: {len(gpus)}", f"  Total GPUs: {sum(gpus)}"]

    return out + ['', '=' * 80]


if __name__ == '__main__':
    with open(sys.argv[1]) as f:
        print('\n'.join(summary_lines(list(csv.DictReader(f)))))
