"""UGE/SGE cluster configuration: summarize the host CSV."""

import csv
import sys

if __name__ == '__main__':
    with open(sys.argv[1]) as f:
        reader = csv.DictReader(f)
        hosts = list(reader)

    print()
    print(f"Total Execution Hosts: {len(hosts)}")
    print()

    # CPUs come from qhost's NCPU / num_proc. Job slots are counted only for
    # hosts whose qhost -F output reported them.
    total_cpus = 0
    cpu_counts = {}
    for host in hosts:
        cpus_str = host.get('num_proc', '')
        if cpus_str.isdigit():
            cpus = int(cpus_str)
            total_cpus += cpus
            cpu_counts[cpus] = cpu_counts.get(cpus, 0) + 1

    print(f"Total CPUs: {total_cpus:,}")
    slots = [int(h['slots_total']) for h in hosts if h.get('slots_total', '').isdigit()]
    if slots:
        print(f"Total Slots: {sum(slots):,} ({len(slots)} hosts report slots)")
    print()

    if cpu_counts:
        print("CPUs per Host Distribution:")
        for cpus in sorted(cpu_counts.keys()):
            count = cpu_counts[cpus]
            print(f"  {cpus:3d} CPUs: {count:4d} hosts = {cpus * count:,} total CPUs")
        print()

    # Memory summary
    hosts_with_memory = [h for h in hosts if h['mem_total_mb'] and h['mem_total_mb'].isdigit() and int(h['mem_total_mb']) > 0]
    if hosts_with_memory:
        total_memory_mb = sum(int(h['mem_total_mb']) for h in hosts_with_memory)
        total_memory_tb = total_memory_mb / 1024 / 1024
        print(f"Total Memory: {total_memory_tb:.1f} TB ({len(hosts_with_memory)} hosts with memory info)")
        print()

    # Architecture
    arch_counts = {}
    for host in hosts:
        arch = host['arch'] if host['arch'] else 'unknown'
        arch_counts[arch] = arch_counts.get(arch, 0) + 1

    if arch_counts:
        print("Architectures:")
        for arch in sorted(arch_counts.keys()):
            count = arch_counts[arch]
            print(f"  {arch:20s}: {count:4d} hosts")
        print()

    print("="*80)
