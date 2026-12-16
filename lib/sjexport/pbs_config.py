"""PBS cluster configuration: parse pbsnodes -a output into a node CSV.

PBS Pro and OpenPBS print one block per node: the name in column 1, then
indented "key = value" lines (pcpus, resources_available.ncpus,
resources_available.mem, resources_available.ngpus, ...). Torque prints np,
gpus and properties as their own lines, and the memory inside the status
line: "status = rectime=...,ncpus=16,physmem=65842412kb,totmem=...".
"""

import csv
import sys

from sjexport.pbs_jobs import pbs_mem_mb

FIELDNAMES = [
    'hostname', 'cpus', 'memory_mb', 'node_type', 'state',
    'state_simplified', 'gpus', 'properties'
]

# CPU count attributes, best first: what the scheduler hands out, then
# Torque's np, then PBS Pro's physical count
CPU_KEYS = ('resources_available.ncpus', 'np', 'pcpus')
GPU_KEYS = ('resources_available.ngpus', 'gpus')
PROPERTY_KEYS = ('properties', 'resources_available.feature')


def status_values(status):
    """Split Torque's "rectime=1,physmem=65842412kb,..." status into a dict."""
    values = {}
    for item in status.split(','):
        key, sep, value = item.partition('=')
        if sep:
            values[key.strip()] = value.strip()
    return values


def parse_pbsnodes(lines):
    """Parse pbsnodes -a output into one {attribute: value} dict per node."""
    nodes = []
    current = None
    for raw in lines:
        line = raw.rstrip('\r\n')
        if not line.strip():
            continue
        if not line[0].isspace():
            current = {'hostname': line.strip()}
            nodes.append(current)
            continue
        key, sep, value = line.strip().partition('=')
        if current is not None and sep:
            current[key.strip()] = value.strip()
    return nodes


def simplify_state(state):
    """free -> idle, job-* or busy -> allocated, down or offline -> down; else as is."""
    state = state.lower()
    if not state:
        return ''
    if 'down' in state or 'offline' in state:
        return 'down'
    if 'free' in state:
        return 'idle'
    if 'job' in state or 'busy' in state:
        return 'allocated'
    return state


def node_row(attrs):
    """Build the CSV row for one node. What pbsnodes didn't report stays blank (#25)."""
    cpus = next((attrs[k] for k in CPU_KEYS if attrs.get(k, '').isdigit()), '')
    gpus = next((attrs[k] for k in GPU_KEYS if attrs.get(k, '').isdigit()), '')
    properties = next((attrs[k] for k in PROPERTY_KEYS if attrs.get(k)), '')

    # PBS Pro sizes without a unit are bytes; Torque's physmem carries "kb".
    memory_mb = pbs_mem_mb(attrs.get('resources_available.mem', ''), 'b')
    if not memory_mb:
        memory_mb = pbs_mem_mb(status_values(attrs.get('status', '')).get('physmem', ''), 'kb')

    # node_type is derived, so it is always filled
    is_gpu = (gpus.isdigit() and int(gpus) > 0) or 'gpu' in properties.lower() \
        or 'gpu' in attrs.get('gpu_status', '').lower()
    state = attrs.get('state', '')
    return {
        'hostname': attrs['hostname'],
        'cpus': cpus,
        'memory_mb': memory_mb,
        'node_type': 'gpu' if is_gpu else 'compute',
        'state': state,
        'state_simplified': simplify_state(state),
        'gpus': gpus,
        'properties': properties,
    }


if __name__ == '__main__':
    with open(sys.argv[1]) as f:
        rows = [node_row(attrs) for attrs in parse_pbsnodes(f)]
    print(f"Parsed {len(rows)} nodes", file=sys.stderr)

    with open(sys.argv[2], 'w', newline='') as csvfile:
        writer = csv.DictWriter(csvfile, fieldnames=FIELDNAMES)
        writer.writeheader()
        writer.writerows(rows)

    print(f"Wrote {len(rows)} nodes to {sys.argv[2]}", file=sys.stderr)
