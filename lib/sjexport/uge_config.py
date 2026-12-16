"""UGE/SGE cluster configuration: parse qhost output into a host CSV."""

import csv
import re
import sys

from sjexport.common import parse_xml_file

if __name__ == '__main__':
    use_xml = sys.argv[1] == 'true'
    xml_file = sys.argv[2]
    text_file = sys.argv[3]
    output_file = sys.argv[4]

    hosts = []

    if use_xml:
        # Parse XML output
        print("Parsing XML output...", file=sys.stderr)
        try:
            root = parse_xml_file(xml_file)

            for host in root.findall('.//host'):
                hostname = host.get('name')

                # Skip global/summary entries
                if hostname in ['global', '-']:
                    continue

                host_data = {
                    'hostname': hostname,
                    'num_proc': '',
                    'num_cores': '',
                    'mem_total': '',
                    'mem_used': '',
                    'load_avg': '',
                    'arch': '',
                    'slots': '',
                    'slots_used': '',
                    'slots_total': ''
                }

                # Extract resource values from hostvalue elements
                for hostvalue in host.findall('.//hostvalue'):
                    name = hostvalue.get('name')
                    value = hostvalue.text if hostvalue.text else ''

                    if name == 'num_proc':
                        host_data['num_proc'] = value
                    elif name == 'num_cores':
                        host_data['num_cores'] = value
                    elif name == 'm_mem_total':
                        # Memory in bytes, convert to MB
                        try:
                            mem_bytes = float(value)
                            mem_mb = int(mem_bytes / (1024 * 1024))
                            host_data['mem_total'] = str(mem_mb)
                        except Exception:
                            host_data['mem_total'] = value
                    elif name == 'm_mem_used':
                        try:
                            mem_bytes = float(value)
                            mem_mb = int(mem_bytes / (1024 * 1024))
                            host_data['mem_used'] = str(mem_mb)
                        except Exception:
                            host_data['mem_used'] = value
                    elif name == 'load_avg':
                        host_data['load_avg'] = value
                    elif name == 'arch':
                        host_data['arch'] = value
                    elif name == 'slots':
                        host_data['slots_total'] = value
                    elif name == 'slots_used':
                        host_data['slots_used'] = value

                hosts.append(host_data)

        except Exception as e:
            print(f"Error parsing XML: {e}", file=sys.stderr)
            print("Falling back to text parsing...", file=sys.stderr)
            use_xml = False

    if not use_xml:
        # Parse text output
        print("Parsing text output...", file=sys.stderr)
        try:
            with open(text_file) as f:
                lines = f.readlines()

            # Text format has header and data lines
            # HOSTNAME                ARCH         NCPU NSOC NCOR NTHR  LOAD  MEMTOT  MEMUSE  SWAPTO  SWAPUS
            # -------------------------------------------------------------------------------
            # global                  -               -    -    -    -     -       -       -       -       -
            # host1                   lx-amd64        32   2   16    2  1.05   128.0G    4.5G    16.0G    0.0

            in_data = False
            for line in lines:
                line = line.strip()

                # Skip separator lines
                if line.startswith('---'):
                    in_data = True
                    continue

                # Skip empty lines
                if not line:
                    continue

                # Skip header
                if line.startswith('HOSTNAME'):
                    continue

                # Skip global summary
                if line.startswith('global'):
                    continue

                if in_data:
                    # Parse data line
                    parts = line.split()
                    if len(parts) >= 2:
                        hostname = parts[0]
                        arch = parts[1] if len(parts) > 1 else ''

                        host_data = {
                            'hostname': hostname,
                            'arch': arch,
                            'num_proc': parts[2] if len(parts) > 2 and parts[2] != '-' else '',
                            'mem_total': parts[6] if len(parts) > 6 and parts[6] != '-' else '',
                            'load_avg': parts[5] if len(parts) > 5 and parts[5] != '-' else '',
                            'slots_total': parts[2] if len(parts) > 2 and parts[2] != '-' else ''  # NCPU
                        }

                        # Parse memory (format: "128.0G", "8192.0M")
                        if host_data['mem_total']:
                            mem_str = host_data['mem_total']
                            mem_match = re.match(r'([\d.]+)([GMKT])?', mem_str)
                            if mem_match:
                                mem_value = float(mem_match.group(1))
                                mem_unit = mem_match.group(2) if mem_match.group(2) else 'M'

                                # Convert to MB
                                if mem_unit == 'G':
                                    mem_mb = int(mem_value * 1024)
                                elif mem_unit == 'K':
                                    mem_mb = int(mem_value / 1024)
                                elif mem_unit == 'T':
                                    mem_mb = int(mem_value * 1024 * 1024)
                                else:
                                    mem_mb = int(mem_value)

                                host_data['mem_total'] = str(mem_mb)

                        hosts.append(host_data)

        except Exception as e:
            print(f"Error parsing text: {e}", file=sys.stderr)

    print(f"Parsed {len(hosts)} hosts", file=sys.stderr)

    # Write CSV
    fieldnames = [
        'hostname', 'num_proc', 'mem_total_mb', 'slots_total',
        'arch', 'load_avg'
    ]

    with open(output_file, 'w', newline='') as csvfile:
        writer = csv.DictWriter(csvfile, fieldnames=fieldnames, extrasaction='ignore')
        writer.writeheader()
        for host in hosts:
            # Map fields
            row = {
                'hostname': host.get('hostname', ''),
                'num_proc': host.get('num_proc', host.get('num_cores', '')),
                'mem_total_mb': host.get('mem_total', '0'),
                'slots_total': host.get('slots_total', host.get('num_proc', '')),
                'arch': host.get('arch', ''),
                'load_avg': host.get('load_avg', '')
            }
            writer.writerow(row)

    print(f"Wrote {len(hosts)} hosts to {output_file}", file=sys.stderr)
