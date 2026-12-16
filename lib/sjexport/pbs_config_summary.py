"""PBS cluster configuration: summarize the node CSV."""

import csv
import sys

if __name__ == '__main__':
    with open(sys.argv[1]) as f:
        reader = csv.DictReader(f)
        nodes = list(reader)

    print()
    print(f"Total Nodes: {len(nodes)}")
    print()

    # Count by state
    state_counts = {}
    for node in nodes:
        state = node['state_simplified']
        state_counts[state] = state_counts.get(state, 0) + 1

    print("Nodes by State:")
    for state in sorted(state_counts.keys()):
        count = state_counts[state]
        pct = count / len(nodes) * 100
        print(f"  {state:15s}: {count:4d} nodes ({pct:5.1f}%)")
    print()

    # Count CPUs
    total_cpus = 0
    cpu_counts = {}
    for node in nodes:
        cpus_str = node['cpus']
        if cpus_str and cpus_str.isdigit():
            cpus = int(cpus_str)
            total_cpus += cpus
            cpu_counts[cpus] = cpu_counts.get(cpus, 0) + 1

    print(f"Total CPUs: {total_cpus:,}")
    print()

    if cpu_counts:
        print("CPUs per Node Distribution:")
        for cpus in sorted(cpu_counts.keys()):
            count = cpu_counts[cpus]
            total = cpus * count
            print(f"  {cpus:3d} CPUs: {count:4d} nodes = {total:,} total CPUs")
        print()

    # Memory summary
    nodes_with_memory = [n for n in nodes if n['memory_mb'] and n['memory_mb'].isdigit() and int(n['memory_mb']) > 0]
    if nodes_with_memory:
        total_memory_mb = sum(int(n['memory_mb']) for n in nodes_with_memory)
        total_memory_tb = total_memory_mb / 1024 / 1024
        print(f"Total Memory: {total_memory_tb:.1f} TB ({len(nodes_with_memory)} nodes with memory info)")
        print()

    # Node types
    type_counts = {}
    for node in nodes:
        ntype = node['node_type']
        type_counts[ntype] = type_counts.get(ntype, 0) + 1

    print("Node Types:")
    for ntype in sorted(type_counts.keys()):
        count = type_counts[ntype]
        pct = count / len(nodes) * 100
        print(f"  {ntype:10s}: {count:4d} nodes ({pct:5.1f}%)")

    # GPU nodes
    gpu_nodes = [n for n in nodes if n.get('gpus') and int(n.get('gpus', '0')) > 0]
    if gpu_nodes:
        total_gpus = sum(int(n['gpus']) for n in gpu_nodes)
        print("\nGPU Details:")
        print(f"  GPU Nodes: {len(gpu_nodes)}")
        print(f"  Total GPUs: {total_gpus}")

    print()
    print("="*80)
