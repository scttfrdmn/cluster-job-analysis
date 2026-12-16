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

    # Count slots (CPUs)
    total_slots = 0
    slot_counts = {}
    for host in hosts:
        slots_str = host['slots_total']
        if slots_str and slots_str.isdigit():
            slots = int(slots_str)
            total_slots += slots
            slot_counts[slots] = slot_counts.get(slots, 0) + 1

    print(f"Total Slots (CPUs): {total_slots:,}")
    print()

    if slot_counts:
        print("Slots per Host Distribution:")
        for slots in sorted(slot_counts.keys()):
            count = slot_counts[slots]
            total = slots * count
            print(f"  {slots:3d} slots: {count:4d} hosts = {total:,} total slots")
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
