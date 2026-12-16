"""SLURM cluster configuration: summarize the sinfo node CSV."""

import csv
import sys

if __name__ == '__main__':
    nodes = {}
    with open(sys.argv[1]) as f:
        reader = csv.DictReader(f)
        for row in reader:
            node = row['NodeName']
            nodes[node] = {
                'cpus': int(row['CPUs']) if row['CPUs'].isdigit() else 0,
                'memory': int(row['Memory']) if row['Memory'].isdigit() else 0,
                'gres': row['Gres'],
                'partition': row['Partition'],
                'state': row['State']
            }

    print("="*80)
    print("SLURM CLUSTER CONFIGURATION SUMMARY")
    print("="*80)
    print()
    print(f"Total Nodes: {len(nodes)}")
    print()

    # Count by state
    states = {}
    for info in nodes.values():
        state = info['state'].split('+')[0].split('*')[0]  # Remove flags
        states[state] = states.get(state, 0) + 1

    print("Nodes by State:")
    for state, count in sorted(states.items()):
        print(f"  {state:15s}: {count:4d} nodes")
    print()

    # Count CPUs
    total_cpus = sum(n['cpus'] for n in nodes.values())
    cpu_counts = {}
    for info in nodes.values():
        cpus = info['cpus']
        cpu_counts[cpus] = cpu_counts.get(cpus, 0) + 1

    print(f"Total CPUs: {total_cpus:,}")
    print()
    print("CPUs per Node Distribution:")
    for cpus, count in sorted(cpu_counts.items()):
        print(f"  {cpus:3d} CPUs: {count:4d} nodes ({count*cpus:,} total CPUs)")
    print()

    # GPU nodes
    gpu_nodes = [n for n, info in nodes.items() if info['gres'] and 'gpu' in info['gres'].lower()]
    print(f"GPU Nodes: {len(gpu_nodes)}")
    if gpu_nodes:
        print("  GPU Types:")
        gpu_types = {}
        for node in gpu_nodes:
            gres = nodes[node]['gres']
            gpu_types[gres] = gpu_types.get(gres, 0) + 1
        for gtype, count in sorted(gpu_types.items()):
            print(f"    {gtype}: {count} nodes")
    print()

    # Partitions
    partitions = {}
    for info in nodes.values():
        part = info['partition']
        if part not in partitions:
            partitions[part] = {'nodes': 0, 'cpus': 0}
        partitions[part]['nodes'] += 1
        partitions[part]['cpus'] += info['cpus']

    print("Partitions:")
    for part, stats in sorted(partitions.items()):
        print(f"  {part:20s}: {stats['nodes']:4d} nodes, {stats['cpus']:6,} CPUs")

    print()
    print("="*80)
