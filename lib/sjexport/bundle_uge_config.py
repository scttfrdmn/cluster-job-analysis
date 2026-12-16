"""Cluster config bundle: parse qhost -F -xml output into a host CSV."""

import csv
import sys

from sjexport.common import parse_xml_file

if __name__ == '__main__':
    root = parse_xml_file(sys.argv[1])

    hosts = []
    for host in root.findall('.//host'):
        hostname = host.get('name')
        if hostname == 'global':
            continue

        host_data = {'hostname': hostname}

        # Extract resource values
        for hostvalue in host.findall('.//hostvalue'):
            name = hostvalue.get('name')
            value = hostvalue.text
            if name in ['num_proc', 'mem_total', 'slots']:
                host_data[name] = value

        hosts.append(host_data)

    # Write CSV
    with open(sys.argv[2], 'w', newline='') as f:
        fieldnames = ['hostname', 'num_proc', 'mem_total', 'slots']
        writer = csv.DictWriter(f, fieldnames=fieldnames, extrasaction='ignore')
        writer.writeheader()
        writer.writerows(hosts)

    print(f"Exported {len(hosts)} hosts", file=sys.stderr)
