"""SLURM cluster configuration: summarize the sinfo node CSV."""

import csv
import sys


def whole(value):
    """A non-negative whole number from a CSV cell, or None."""
    return int(value) if (value or '').isdigit() else None


def base_state(state):
    """sinfo's state without its flags: "idle*" -> "idle", "mixed+drain" -> "mixed"."""
    return state.split('+')[0].rstrip('*~#!%$@^-') or 'not reported'


def summarize(rows):
    """Nodes (each once) and partitions (each node once per partition) from the sinfo rows."""
    nodes = {}
    partitions = {}
    for row in rows:
        name = row['NodeName']
        nodes.setdefault(name, row)
        part = (row.get('Partition') or '').rstrip('*') or 'not reported'
        stats = partitions.setdefault(part, {'nodes': set(), 'cpus': 0})
        if name not in stats['nodes']:
            stats['nodes'].add(name)
            stats['cpus'] += whole(row.get('CPUs')) or 0
    return nodes, partitions


def summary_lines(rows):
    """The summary report for the sinfo rows, as a list of lines."""
    nodes, partitions = summarize(rows)
    out = ['=' * 80, 'SLURM CLUSTER CONFIGURATION SUMMARY', '=' * 80, '',
           f"Total Nodes: {len(nodes)}", '']

    states = {}
    for node in nodes.values():
        state = base_state(node.get('State') or '')
        states[state] = states.get(state, 0) + 1
    out.append("Nodes by State:")
    for state, count in sorted(states.items()):
        out.append(f"  {state:15s}: {count:4d} nodes")
    out.append('')

    cpu_counts = {}
    for node in nodes.values():
        cpus = whole(node.get('CPUs'))
        if cpus is not None:
            cpu_counts[cpus] = cpu_counts.get(cpus, 0) + 1
    out.append(f"Total CPUs: {sum(c * n for c, n in cpu_counts.items()):,}")
    out.append('')
    if cpu_counts:
        out.append("CPUs per Node Distribution:")
        for cpus, count in sorted(cpu_counts.items()):
            out.append(f"  {cpus:3d} CPUs: {count:4d} nodes ({count * cpus:,} total CPUs)")
        out.append('')

    gpu_types = {}
    for node in nodes.values():
        gres = node.get('Gres') or ''
        if 'gpu' in gres.lower():
            gpu_types[gres] = gpu_types.get(gres, 0) + 1
    out.append(f"GPU Nodes: {sum(gpu_types.values())}")
    if gpu_types:
        out.append("  GPU Types:")
        for gtype, count in sorted(gpu_types.items()):
            out.append(f"    {gtype}: {count} nodes")
    out.append('')

    out.append("Partitions:")
    for part, stats in sorted(partitions.items()):
        out.append(f"  {part:20s}: {len(stats['nodes']):4d} nodes, {stats['cpus']:6,} CPUs")
    return out + ['', '=' * 80]


if __name__ == '__main__':
    with open(sys.argv[1]) as f:
        print('\n'.join(summary_lines(list(csv.DictReader(f)))))
