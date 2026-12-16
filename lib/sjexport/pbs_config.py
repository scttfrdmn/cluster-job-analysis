"""PBS cluster configuration: parse pbsnodes output into a node CSV."""

import csv
import re
import sys

if __name__ == '__main__':
    with open(sys.argv[1]) as f:
        lines = f.readlines()

    nodes = []
    current_node = {}

    for line in lines:
        line = line.rstrip()

        # New node starts with non-indented name
        if line and not line.startswith(' ') and not line.startswith('\t'):
            # Save previous node
            if current_node and 'hostname' in current_node:
                nodes.append(current_node)

            # Start new node
            current_node = {'hostname': line.strip()}
            continue

        # Skip empty lines
        if not line.strip():
            continue

        # Parse attribute lines (indented, format: key = value)
        line = line.strip()
        if '=' in line:
            # Split on first '='
            key, value = line.split('=', 1)
            key = key.strip()
            value = value.strip()

            # Map PBS attributes to our fields
            if key == 'state':
                current_node['state'] = value

            elif key == 'np' or key == 'pcpus':
                # np = number of processors (Torque)
                # pcpus = physical CPUs (PBS Pro)
                current_node['cpus'] = value

            elif key == 'resources_available.ncpus':
                # PBS Pro format
                current_node['cpus'] = value

            elif key == 'resources_available.mem':
                # Memory in PBS Pro
                mem_str = value.lower()
                # Parse formats: "128gb", "131072mb", "128000000kb"
                mem_match = re.match(r'(\d+)(gb|mb|kb)?', mem_str)
                if mem_match:
                    mem_value = int(mem_match.group(1))
                    mem_unit = mem_match.group(2) if mem_match.group(2) else 'kb'

                    # Convert to MB
                    if mem_unit == 'gb':
                        mem_mb = mem_value * 1024
                    elif mem_unit == 'kb':
                        mem_mb = mem_value // 1024
                    else:  # mb
                        mem_mb = mem_value

                    current_node['memory_mb'] = str(mem_mb)

            elif key == 'totmem' or key == 'physmem':
                # Torque format (in KB)
                try:
                    mem_kb = int(value.replace('kb', ''))
                    mem_mb = mem_kb // 1024
                    current_node['memory_mb'] = str(mem_mb)
                except (TypeError, ValueError, OverflowError, OSError):
                    pass  # not a number or time: leave the field blank

            elif key == 'gpus':
                current_node['gpus'] = value

            elif key == 'resources_available.ngpus':
                current_node['gpus'] = value

            elif key == 'gpu_status':
                # Parse GPU info if present
                if value and 'gpu' in value.lower():
                    current_node['node_type'] = 'gpu'

            elif key == 'properties' or key == 'resources_available.feature':
                # Node properties/features
                current_node['properties'] = value
                # Check for GPU in properties
                if 'gpu' in value.lower():
                    current_node['node_type'] = 'gpu'

    # Add last node
    if current_node and 'hostname' in current_node:
        nodes.append(current_node)

    print(f"Parsed {len(nodes)} nodes", file=sys.stderr)

    # Set defaults and node types
    for node in nodes:
        # Default values
        if 'cpus' not in node:
            node['cpus'] = '1'
        if 'memory_mb' not in node:
            node['memory_mb'] = '0'
        if 'state' not in node:
            node['state'] = 'unknown'

        # Determine node type
        if 'node_type' not in node:
            if node.get('gpus') and int(node.get('gpus', '0')) > 0:
                node['node_type'] = 'gpu'
            else:
                node['node_type'] = 'compute'

        # Simplify state
        # PBS states: free, job-exclusive, job-sharing, busy, down, offline, etc.
        state = node['state'].lower()
        if 'free' in state:
            node['state_simplified'] = 'idle'
        elif 'job' in state or 'busy' in state:
            node['state_simplified'] = 'allocated'
        elif 'down' in state or 'offline' in state:
            node['state_simplified'] = 'down'
        else:
            node['state_simplified'] = state

    # Write CSV
    fieldnames = [
        'hostname', 'cpus', 'memory_mb', 'node_type', 'state',
        'state_simplified', 'gpus', 'properties'
    ]

    with open(sys.argv[2], 'w', newline='') as csvfile:
        writer = csv.DictWriter(csvfile, fieldnames=fieldnames, extrasaction='ignore')
        writer.writeheader()
        for node in nodes:
            # Ensure all fields exist
            row = {k: node.get(k, '') for k in fieldnames}
            writer.writerow(row)

    print(f"Wrote {len(nodes)} nodes to {sys.argv[2]}", file=sys.stderr)
