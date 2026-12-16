"""LSF cluster configuration: summarize the host CSV."""

import csv
import sys

if __name__ == '__main__':
    with open(sys.argv[1]) as f:
        reader = csv.DictReader(f)
        hosts = list(reader)

    print()
    print(f"Total Hosts: {len(hosts)}")
    print()

    # Count by status
    status_counts = {}
    for host in hosts:
        status = host['status']
        status_counts[status] = status_counts.get(status, 0) + 1

    print("Hosts by Status:")
    for status, count in sorted(status_counts.items()):
        print(f"  {status:15s}: {count:4d} hosts")
    print()

    # Count CPUs
    total_cpus = 0
    cpu_counts = {}
    for host in hosts:
        cpus_str = host['cpus']
        if cpus_str and cpus_str.isdigit():
            cpus = int(cpus_str)
            total_cpus += cpus
            cpu_counts[cpus] = cpu_counts.get(cpus, 0) + 1

    print(f"Total CPUs: {total_cpus:,}")
    print()

    if cpu_counts:
        print("CPUs per Host Distribution:")
        for cpus, count in sorted(cpu_counts.items()):
            total = cpus * count
            print(f"  {cpus:3d} CPUs: {count:4d} hosts = {total:,} total CPUs")
        print()

    # Memory summary
    hosts_with_memory = [h for h in hosts if h['memory_mb'] and h['memory_mb'].isdigit()]
    if hosts_with_memory:
        total_memory_mb = sum(int(h['memory_mb']) for h in hosts_with_memory)
        total_memory_tb = total_memory_mb / 1024 / 1024
        print(f"Total Memory: {total_memory_tb:.1f} TB ({len(hosts_with_memory)} hosts with memory info)")
        print()

    # Host types
    type_counts = {}
    for host in hosts:
        htype = host['type'] if host['type'] else 'unknown'
        type_counts[htype] = type_counts.get(htype, 0) + 1

    if len(type_counts) > 1 or 'unknown' not in type_counts:
        print("Host Types:")
        for htype, count in sorted(type_counts.items()):
            print(f"  {htype:15s}: {count:4d} hosts")
        print()

    print("="*80)
