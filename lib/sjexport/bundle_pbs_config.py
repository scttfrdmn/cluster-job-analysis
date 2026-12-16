"""Cluster config bundle: parse pbsnodes -a output into a node CSV."""

import csv
import sys

if __name__ == '__main__':
    nodes = []
    current_node = {}

    with open(sys.argv[1]) as f:
        for raw in f:
            line = raw.strip()
            if not line:
                continue

            # A node name starts in column 1; its attributes are indented
            if not raw[0].isspace():
                if current_node:
                    nodes.append(current_node)
                current_node = {'hostname': line}
                continue

            # Parse attributes
            if '=' in line:
                key, value = line.split('=', 1)
                key = key.strip()
                value = value.strip()

                if key == 'state':
                    current_node['state'] = value
                elif key == 'np':
                    current_node['cpus'] = value
                elif key == 'resources_available.ncpus':
                    current_node['cpus'] = value
                elif key == 'resources_available.mem':
                    current_node['memory'] = value

        if current_node:
            nodes.append(current_node)

    # Write CSV
    with open(sys.argv[2], 'w', newline='') as f:
        fieldnames = ['hostname', 'cpus', 'memory', 'state']
        writer = csv.DictWriter(f, fieldnames=fieldnames, extrasaction='ignore')
        writer.writeheader()
        writer.writerows(nodes)

    print(f"Exported {len(nodes)} nodes", file=sys.stderr)
