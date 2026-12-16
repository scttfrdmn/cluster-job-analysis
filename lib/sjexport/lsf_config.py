"""LSF cluster configuration: parse bhosts and lshosts output into a host CSV."""

import csv
import re
import sys

# Parse lshosts -w output if available
# LSF 10.1+ format (9 columns):
#   HOST_NAME  type  model  cpuf  ncpus  ncores  nthreads  memory  swap
# LSF 9.x format (7 columns, no ncores/nthreads):
#   HOST_NAME  type  model  cpuf  ncpus  memory  swap
# Memory is always in MB (integer), though some installs report e.g. "128G".

def parse_lshosts_memory(value):
    """Convert lshosts memory field to MB integer. Handles raw MB int or unit suffix."""
    v = str(value).strip().upper()
    try:
        if v.endswith('G'):
            return int(float(v[:-1]) * 1024)
        elif v.endswith('T'):
            return int(float(v[:-1]) * 1024 * 1024)
        elif v.endswith('K'):
            return int(float(v[:-1]) / 1024)
        elif v.endswith('M'):
            return int(float(v[:-1]))
        else:
            return int(v)
    except (ValueError, TypeError):
        return 0


if __name__ == '__main__':
    bhosts_file = sys.argv[1]
    lshosts_file = sys.argv[2]
    bhosts_detail_file = sys.argv[3]
    output_file = sys.argv[4]

    # Parse bhosts -w output
    # Format:
    # HOST_NAME   STATUS  JL/U  MAX  NJOBS  RUN  SSUSP  USUSP  RSV
    # host1       ok      -     16   2      2    0      0      0

    hosts = {}

    print("Parsing bhosts output...", file=sys.stderr)
    with open(bhosts_file) as f:
        lines = f.readlines()

    # Skip header
    for line in lines[1:]:
        parts = line.split()
        if len(parts) >= 4:
            hostname = parts[0]
            status = parts[1]
            max_slots = parts[3]

            hosts[hostname] = {
                'hostname': hostname,
                'status': status,
                'max_slots': max_slots,
                'cpus': max_slots,  # Default to max_slots, may be refined
                'memory_mb': '',
                'ncpus': '',
                'ncores': '',
                'nthreads': '',
                'model': '',
                'type': ''
            }

    if lshosts_file and lshosts_file != '/dev/null':
        print("Parsing lshosts output...", file=sys.stderr)
        try:
            with open(lshosts_file) as f:
                lines = f.readlines()

            # Detect column layout from header to handle LSF 9.x (7 cols) vs 10.x (9 cols).
            # Warn on unrecognised layouts so admins know data may be incomplete.
            header_parts = lines[0].split() if lines else []
            ncols = len(header_parts)
            has_ncores = 'ncores' in [p.lower() for p in header_parts]

            if ncols == 9:
                print("lshosts: detected LSF 10.x format (9 columns)", file=sys.stderr)
            elif ncols == 7:
                print("lshosts: detected LSF 9.x format (7 columns, no ncores/nthreads)", file=sys.stderr)
            elif ncols > 0:
                print(f"Warning: lshosts has {ncols} columns — unrecognised layout; "
                      "CPU/memory data may be incomplete. Expected 7 (LSF 9.x) or 9 (LSF 10.x).",
                      file=sys.stderr)

            for line in lines[1:]:
                parts = line.split()
                if len(parts) < 6:
                    continue
                hostname = parts[0]
                if hostname not in hosts:
                    continue

                hosts[hostname]['type'] = parts[1]
                hosts[hostname]['model'] = parts[2]
                # parts[3] = cpuf (CPU factor), skip

                if has_ncores and len(parts) >= 9:
                    # LSF 10.x: ncpus=parts[4], ncores=parts[5], nthreads=parts[6], memory=parts[7]
                    hosts[hostname]['ncpus'] = parts[4]
                    hosts[hostname]['ncores'] = parts[5]
                    hosts[hostname]['nthreads'] = parts[6]
                    hosts[hostname]['memory_mb'] = str(parse_lshosts_memory(parts[7]))
                    hosts[hostname]['cpus'] = parts[4]
                elif len(parts) >= 7:
                    # LSF 9.x: ncpus=parts[4], memory=parts[5]
                    hosts[hostname]['ncpus'] = parts[4]
                    hosts[hostname]['memory_mb'] = str(parse_lshosts_memory(parts[5]))
                    hosts[hostname]['cpus'] = parts[4]
                else:
                    print(f"Warning: skipping lshosts row for {hostname} — only {len(parts)} fields",
                          file=sys.stderr)

        except Exception as e:
            print(f"Warning: Could not parse lshosts: {e}", file=sys.stderr)

    # Parse bhosts -l output for detailed resource info
    print("Parsing bhosts -l output...", file=sys.stderr)
    try:
        with open(bhosts_detail_file) as f:
            lines = f.readlines()

        current_host = None
        for line in lines:
            # New host section
            if line.startswith('HOST '):
                host_match = re.search(r'HOST\s+(\S+)', line)
                if host_match:
                    current_host = host_match.group(1)
                continue

            if current_host and current_host in hosts:
                # Look for resource lines
                # Example: "  RESOURCES: mem 128000M..."
                if 'RESOURCES:' in line or 'mem' in line.lower():
                    mem_match = re.search(r'mem\s+(\d+)M', line)
                    if mem_match:
                        hosts[current_host]['memory_mb'] = mem_match.group(1)

    except Exception as e:
        print(f"Warning: Could not parse bhosts -l: {e}", file=sys.stderr)

    print(f"Parsed {len(hosts)} hosts", file=sys.stderr)

    # Write CSV
    fieldnames = [
        'hostname', 'status', 'cpus', 'ncpus', 'ncores', 'nthreads',
        'memory_mb', 'max_slots', 'type', 'model'
    ]

    with open(output_file, 'w', newline='') as csvfile:
        writer = csv.DictWriter(csvfile, fieldnames=fieldnames)
        writer.writeheader()
        writer.writerows(hosts.values())

    print(f"Wrote {len(hosts)} hosts to {output_file}", file=sys.stderr)
