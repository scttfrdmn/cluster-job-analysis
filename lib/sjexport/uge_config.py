"""UGE/SGE cluster configuration: parse qhost output into a host CSV."""

import csv
import sys

from sjexport.common import parse_xml_file
from sjexport.units import qacct_mem_mb

FIELDNAMES = ['hostname', 'num_proc', 'mem_total_mb', 'slots_total', 'arch', 'load_avg']

# Host names qhost uses for its summary rows
SKIP_HOSTS = {'global', '-'}

# qhost text column -> output field. Grid Engine versions name the load column
# LOAD (SGE 6.x) or NLOAD (normalized load: Son of Grid Engine, OGS, Univa,
# Altair), and 6.2u5 onwards add NSOC, NCOR and NTHR, which shift the columns.
TEXT_COLUMNS = {'ARCH': 'arch', 'NCPU': 'num_proc', 'LOAD': 'load_avg',
                'NLOAD': 'load_avg', 'MEMTOT': 'mem_total_mb'}


def blank_if_dash(value):
    """qhost prints '-' for a value it doesn't have."""
    value = (value or '').strip()
    return '' if value == '-' else value


def whole_number(value):
    """'16.000000' or '16' as '16'; '' for anything else (qhost -F prints floats)."""
    try:
        number = float(value)
    except (TypeError, ValueError):
        return ''
    return str(int(number)) if number >= 0 else ''


def new_host(hostname):
    record = dict.fromkeys(FIELDNAMES, '')
    record['hostname'] = hostname
    return record


def parse_qhost_xml(root):
    """Hosts from `qhost -F -xml`, as dicts with the FIELDNAMES keys.

    Host values come as <hostvalue name='...'>: arch_string, num_proc,
    load_avg and mem_total, printed like the text output ('251.6G'). Host
    resources from -F come as <resourcevalue name='...'>; a 'slots'
    resource there gives slots_total. Univa's m_mem_total is used when
    mem_total is missing.
    """
    hosts = []
    for host in root.iter('host'):
        hostname = host.get('name')
        if not hostname or hostname in SKIP_HOSTS:
            continue
        values = {hv.get('name'): blank_if_dash(hv.text) for hv in host.iter('hostvalue')}
        resources = {rv.get('name'): blank_if_dash(rv.text) for rv in host.iter('resourcevalue')}
        record = new_host(hostname)
        record['arch'] = values.get('arch_string') or values.get('arch', '')
        record['num_proc'] = values.get('num_proc', '')
        record['load_avg'] = values.get('load_avg', '')
        record['mem_total_mb'] = qacct_mem_mb(values.get('mem_total')
                                              or resources.get('m_mem_total'))
        record['slots_total'] = whole_number(resources.get('slots'))
        hosts.append(record)
    return hosts


def parse_qhost_text(lines):
    """Hosts from plain `qhost` output, reading columns by their header name.

    qhost doesn't show job slots, so slots_total is blank.
    """
    hosts = []
    columns = None
    for line in lines:
        parts = line.split()
        if not parts or line.startswith('---'):
            continue
        if parts[0] == 'HOSTNAME':
            columns = {name: idx for idx, name in enumerate(parts)}
            continue
        # Lines before the header, and the resource lines qhost -F indents
        # under each host, aren't host rows.
        if columns is None or line[:1].isspace() or parts[0] in SKIP_HOSTS:
            continue
        record = new_host(parts[0])
        for column, field in TEXT_COLUMNS.items():
            idx = columns.get(column)
            if idx is not None and idx < len(parts):
                record[field] = blank_if_dash(parts[idx])
        record['mem_total_mb'] = qacct_mem_mb(record['mem_total_mb'])
        hosts.append(record)
    return hosts


if __name__ == '__main__':
    use_xml = sys.argv[1] == 'true'
    xml_file = sys.argv[2]
    text_file = sys.argv[3]
    output_file = sys.argv[4]

    hosts = []
    if use_xml:
        print("Parsing XML output...", file=sys.stderr)
        try:
            hosts = parse_qhost_xml(parse_xml_file(xml_file))
        except (OSError, ValueError, SyntaxError) as e:
            # ElementTree's ParseError is a SyntaxError; a refused DTD is a ValueError
            print(f"Error parsing XML: {e}", file=sys.stderr)
            print("Falling back to text parsing...", file=sys.stderr)
            use_xml = False

    if not use_xml:
        print("Parsing text output...", file=sys.stderr)
        try:
            with open(text_file) as f:
                hosts = parse_qhost_text(f)
        except OSError as e:
            print(f"Error reading text output: {e}", file=sys.stderr)

    print(f"Parsed {len(hosts)} hosts", file=sys.stderr)

    with open(output_file, 'w', newline='') as csvfile:
        writer = csv.DictWriter(csvfile, fieldnames=FIELDNAMES)
        writer.writeheader()
        for host in hosts:
            writer.writerow(host)

    print(f"Wrote {len(hosts)} hosts to {output_file}", file=sys.stderr)
