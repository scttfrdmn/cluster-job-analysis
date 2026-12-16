"""Anonymize exported job and cluster tables (CSV, JSON or JSON Lines) with stable IDs
from a private mapping file."""

import csv
import hashlib
import hmac
import json
import os
import random
import re
import secrets
import sys
import tempfile
from itertools import islice, product

from sjexport.tables import TableError, open_table, table_writer

MAPPING_FORMAT = 'scheduler-job-export-anonymization-mapping'
MAPPING_VERSION = 2

# Lower-cased header -> mapping category
ID_COLUMNS = {
    'user': 'user', 'uid': 'user', 'username': 'user',
    'group': 'group', 'gid': 'group', 'groupname': 'group',
    'account': 'account',
    'partition': 'partition',
    'queue': 'queue',
    'qos': 'qos',
    'reservation': 'reservation',
    'pe_name': 'pe',
    'hostname': 'node', 'nodename': 'node', 'nodelist': 'node',
    'host': 'node', 'node': 'node', 'exec_host': 'node',
}

# Mapping category -> ID prefix
PREFIXES = {
    'user': 'user', 'group': 'group', 'account': 'account',
    'partition': 'partition', 'queue': 'queue', 'qos': 'qos',
    'reservation': 'reservation', 'pe': 'pe', 'node': 'node',
    'project': 'project',
}

# --project-pattern: the pattern comes in this environment variable rather than
# on the command line, so it isn't shown to other users in the process list.
PROJECT_PATTERN_ENV = 'ANON_PROJECT_PATTERN'
PROJECT_COLUMN = 'project'

# Categories whose cells can hold a comma-separated list (for example the
# partitions a pending SLURM job was submitted to).
LIST_CATEGORIES = {'partition', 'queue', 'qos', 'reservation'}

JOB_NAME_COLUMNS = {'job_name', 'jobname'}

# Columns produced by the export scripts that hold times, counts, states and
# hardware descriptions. These cannot identify a person or site.
SAFE_COLUMNS = {
    'scheduler', 'scheduler_version', 'job_id',
    'cpus', 'cpus_req', 'cpus_alloc', 'gpus', 'gpu_count', 'gpu_types', 'gpu_req',
    'mem_req', 'mem_req_basis', 'mem_used', 'mem_used_total',
    'nodes', 'nodes_estimated', 'node_type', 'slots', 'slots_total',
    'slots_per_host', 'allocation_rule',
    'submit_time', 'eligible_time', 'start_time', 'end_time',
    'exit_status', 'status', 'state', 'state_simplified', 'wait_reason',
    'runaway',
    'cpu_time_used', 'walltime_used', 'walltime_req', 'priority',
    'gpu_util_max', 'gpu_mem_max_mb',
    'memory', 'memory_mb', 'mem_total', 'mem_total_mb', 'max_jobs',
    'max_slots', 'num_proc', 'ncores', 'ncpus', 'nthreads', 'load_avg',
    'model', 'type', 'arch', 'gres', 'cpuallocation',
    # su_report.sh: per-job service units and the summaries' totals and periods
    'core_hours', 'cpu_hours', 'gpu_hours', 'mem_gb_hours', 'su_weight', 'su',
    'jobs', 'avg_su_per_job', 'day', 'week', 'month',
}

# Placeholder values the schedulers write instead of a host name.
NODE_SENTINELS = {'None assigned', 'None', '(null)', 'N/A', 'Unknown', 'unknown'}

NAME_PATTERN = re.compile(r'^[A-Za-z0-9._@-]+$')
HOSTLIST_PATTERN = re.compile(r'^[A-Za-z0-9._:,@+/*\[\]-]+$')
ID_PATTERN = re.compile(r'^[a-z]+_(\d+)$')
BRACKET_RE = re.compile(r'\[([^\[\]]*)\]')
RANGE_RE = re.compile(r'^(\d+)(?:-(\d+))?$')
# Optional "N*" (LSF) or "slot1@" (HTCondor) prefix, the host, and an optional
# "/0*4" (PBS) or ":port" suffix.
HOST_TOKEN_RE = re.compile(r'^(?P<prefix>\d+\*|[^@\[\]/]*@)?(?P<host>[^/:]+?)(?P<suffix>[/:].*)?$')
MAX_EXPANSION = 100000

SAMPLE_ROWS = 10


class AnonymizerError(Exception):
    pass


def err(message):
    print(f"ERROR: {message}", file=sys.stderr)


def classify(header):
    """Return one (index, name, kind, category) tuple per column.

    kind is 'id' (mapped to IDs), 'jobname', 'safe' or 'unreviewed'.
    """
    columns = []
    for idx, name in enumerate(header):
        key = name.strip().lower()
        if key in ID_COLUMNS:
            columns.append((idx, name, 'id', ID_COLUMNS[key]))
        elif key in JOB_NAME_COLUMNS:
            columns.append((idx, name, 'jobname', None))
        elif key in SAFE_COLUMNS:
            columns.append((idx, name, 'safe', None))
        else:
            columns.append((idx, name, 'unreviewed', None))
    return columns


def cell(row, idx):
    return row[idx] if idx < len(row) else ''


# ---------------------------------------------------------------------------
# Host lists
# ---------------------------------------------------------------------------

def split_top_level(text):
    """Split on ',' and '+' outside brackets. Returns (tokens, separators)."""
    tokens, separators, current, depth = [], [], [], 0
    for ch in text:
        if ch == '[':
            depth += 1
        elif ch == ']':
            depth = max(0, depth - 1)
        if depth == 0 and ch in ',+':
            tokens.append(''.join(current))
            separators.append(ch)
            current = []
        else:
            current.append(ch)
    tokens.append(''.join(current))
    return tokens, separators


def expand_host(host):
    """Expand a SLURM-style host expression such as rack[1-2]-n[01-03,07].

    Returns a list of host names, or None if the expression can't be parsed.
    """
    if '[' not in host and ']' not in host:
        return [host]
    parts = BRACKET_RE.split(host)
    literals, groups = parts[0::2], parts[1::2]
    if any('[' in lit or ']' in lit for lit in literals):
        return None
    choices = []
    total = 1
    for group in groups:
        values = []
        for item in group.split(','):
            m = RANGE_RE.match(item.strip())
            if not m:
                return None
            lo, hi = m.group(1), m.group(2)
            if hi is None:
                values.append(lo)
                continue
            if int(hi) < int(lo) or int(hi) - int(lo) >= MAX_EXPANSION:
                return None
            width = len(lo)
            values.extend(str(n).zfill(width) for n in range(int(lo), int(hi) + 1))
        total *= len(values)
        if total > MAX_EXPANSION:
            return None
        choices.append(values)
    hosts = []
    for combo in product(*choices):
        name = literals[0]
        for value, literal in zip(combo, literals[1:]):
            name += value + literal
        hosts.append(name)
    return hosts


def rewrite_host_token(token, lookup):
    token = token.strip()
    if not token:
        return token
    m = HOST_TOKEN_RE.match(token)
    if not m:
        return lookup(token)
    prefix = m.group('prefix') or ''
    suffix = m.group('suffix') or ''
    host = m.group('host')
    hosts = expand_host(host)
    if hosts is None:
        # Can't parse it: map the whole expression rather than pass it through.
        hosts = [host]
    return ','.join(prefix + lookup(h) + suffix for h in hosts)


def rewrite_hosts(value, lookup):
    if value.strip() in NODE_SENTINELS:
        return value
    tokens, separators = split_top_level(value)
    out = rewrite_host_token(tokens[0], lookup)
    for sep, token in zip(separators, tokens[1:]):
        out += sep + rewrite_host_token(token, lookup)
    return out


def rewrite_list_item(category, name, lookup):
    """Rewrite one name from a partition, queue, QoS or reservation cell."""
    # sinfo marks the default partition with a trailing '*' (compute*), while
    # sacct writes it without (compute). Map the name without the mark, so it
    # gets the same ID in cluster config and job files, and keep the mark.
    if category == 'partition' and len(name) > 1 and name.endswith('*'):
        return lookup(name[:-1]) + '*'
    return lookup(name)


def rewrite(category, value, lookup):
    """Rewrite one cell, calling lookup(name) for every name in it."""
    if not value:
        return value
    if category == 'node':
        return rewrite_hosts(value, lookup)
    if category in LIST_CATEGORIES:
        return ','.join(rewrite_list_item(category, part.strip(), lookup)
                        for part in value.split(',') if part.strip())
    return lookup(value)


# ---------------------------------------------------------------------------
# Mapping file
# ---------------------------------------------------------------------------

def new_mapping():
    return {
        'format': MAPPING_FORMAT,
        'version': MAPPING_VERSION,
        'notice': 'CONFIDENTIAL - this file reverses the anonymization. Keep it private (chmod 600).',
        'hmac_key': secrets.token_hex(32),
        'maps': {},
    }


def load_mapping(path):
    if not os.path.exists(path) or os.path.getsize(path) == 0:
        return new_mapping()
    try:
        with open(path, encoding='utf-8') as fh:
            data = json.load(fh)
    except (ValueError, UnicodeDecodeError):
        data = None
    if not isinstance(data, dict) or data.get('format') != MAPPING_FORMAT:
        raise AnonymizerError(
            f"Existing mapping file '{path}' is not in the JSON mapping format "
            "(it may come from version 1.2 or earlier). Its IDs can't be reused. "
            "Move it aside or give a different mapping file path.")
    if data.get('version') != MAPPING_VERSION:
        raise AnonymizerError(
            f"Mapping file '{path}' has unsupported version {data.get('version')!r}.")
    maps = data.get('maps')
    key = data.get('hmac_key')
    if not isinstance(maps, dict) or not all(
            isinstance(m, dict) and all(isinstance(k, str) and isinstance(v, str)
                                        for k, v in m.items())
            for m in maps.values()):
        raise AnonymizerError(f"Mapping file '{path}' is damaged: bad 'maps' section.")
    if not isinstance(key, str) or not re.match(r'^[0-9a-f]{64}$', key):
        raise AnonymizerError(f"Mapping file '{path}' is damaged: bad 'hmac_key'.")
    return data


def write_mapping(path, data):
    """Write the mapping atomically with permissions 600."""
    directory = os.path.dirname(os.path.abspath(path))
    fd, tmp_path = tempfile.mkstemp(prefix='.anon-mapping-', dir=directory)
    try:
        with os.fdopen(fd, 'w', encoding='utf-8') as fh:
            json.dump(data, fh, indent=2, sort_keys=True)
            fh.write('\n')
            fh.flush()
            os.fsync(fh.fileno())
        os.chmod(tmp_path, 0o600)
        os.replace(tmp_path, path)
    except BaseException:
        try:
            os.unlink(tmp_path)
        except OSError:
            pass
        raise


def assign_ids(category_map, category, names, shuffle=False):
    """Give each new name the next free ID. Returns the count.

    New names are numbered in sorted order, so the IDs don't depend on row
    order. With shuffle, they are numbered in random order instead, for names
    whose sorted order would itself tell something (real project numbers).
    """
    used = [int(m.group(1)) for m in (ID_PATTERN.match(v) for v in category_map.values()) if m]
    next_id = max(used, default=0) + 1
    new_names = sorted(n for n in names if n not in category_map)
    if shuffle:
        random.SystemRandom().shuffle(new_names)
    for name in new_names:
        category_map[name] = f"{PREFIXES[category]}_{next_id:04d}"
        next_id += 1
    return len(new_names)


def hash_job_name(key_hex, user, name):
    message = (user + '\0' + name).encode('utf-8')
    digest = hmac.new(bytes.fromhex(key_hex), message, hashlib.sha256).hexdigest()
    return 'job_' + digest[:16]


# ---------------------------------------------------------------------------
# Projects (--project-pattern)
# ---------------------------------------------------------------------------
# Error messages here never include the pattern, account names or captured
# text: the pattern can describe a site's naming scheme.

def project_pattern():
    """Return the compiled --project-pattern, or None if it wasn't given."""
    if PROJECT_PATTERN_ENV not in os.environ:
        return None
    try:
        pattern = re.compile(os.environ[PROJECT_PATTERN_ENV])
    except re.error as exc:
        where = f" (error at position {exc.pos})" if exc.pos is not None else ''
        raise AnonymizerError(
            f"--project-pattern is not a valid regular expression{where}.") from None
    if pattern.groups != 1:
        raise AnonymizerError(
            "--project-pattern needs exactly one capture group, such as "
            f"'proj([0-9]+)'; it has {pattern.groups}.")
    return pattern


def project_account_index(header):
    """Return the index of the account column the project is read from."""
    if any(name.strip().lower() == PROJECT_COLUMN for name in header):
        raise AnonymizerError(
            f"The input already has a '{PROJECT_COLUMN}' column, which "
            "--project-pattern would overwrite. Rename or remove it first.")
    for idx, name in enumerate(header):
        if ID_COLUMNS.get(name.strip().lower()) == 'account':
            return idx
    raise AnonymizerError(
        "--project-pattern needs an 'account' column in the input, and there is none.")


def project_number(pattern, account):
    """Return the text the pattern captures from an account name, or None."""
    match = pattern.search(account)
    if not match or not match.group(1):
        return None
    return match.group(1)


# ---------------------------------------------------------------------------
# Modes
# ---------------------------------------------------------------------------

def check(input_path):
    """Detect columns and sample the data. Exit 0 if fine, 2 on warnings."""
    with open_table(input_path, errors='replace') as (header, reader):
        if not header:
            raise AnonymizerError('Input file is empty.')
        columns = classify(header)
        if project_pattern() is not None:
            project_account_index(header)
        sample = list(islice(reader, SAMPLE_ROWS))

    id_columns = [c for c in columns if c[2] == 'id']
    if not id_columns:
        raise AnonymizerError(
            'No user, group, account, partition or host columns found in the header. '
            'Expected columns such as: user, group, account, partition, nodelist, hostname.')

    for idx, name, _kind, category in id_columns:
        print(f"Found {category} column: '{name}' (position {idx + 1})")

    warnings = 0
    for idx, name, _kind, category in id_columns:
        values = [cell(row, idx) for row in sample if cell(row, idx)]
        if not values:
            print(f"Column '{name}' is empty in the first {SAMPLE_ROWS} rows")
            continue
        if category == 'node':
            bad = [v for v in values if v.strip() not in NODE_SENTINELS
                   and not HOSTLIST_PATTERN.match(v)]
        elif category in ('user', 'group'):
            bad = [v for v in values if not NAME_PATTERN.match(v)]
        else:
            bad = []
        if bad:
            warnings += 1
            print(f"WARNING: {category} column '{name}' has unexpected characters, "
                  "so the columns may be misdetected. Sample values:", file=sys.stderr)
            for value in bad[:3]:
                print(f"    {value[:80]}", file=sys.stderr)
        else:
            print(f"Column '{name}' data looks valid")
    return 2 if warnings else 0


def run(input_path, output_path, mapping_path, job_names_mode):
    pattern = project_pattern()
    mapping = load_mapping(mapping_path)
    maps = mapping['maps']

    # Pass 1: collect every name, so IDs can be assigned in sorted order
    # rather than in order of appearance.
    with open_table(input_path) as (header, reader):
        if not header:
            raise AnonymizerError('Input file is empty.')
        columns = classify(header)
        account_idx = project_account_index(header) if pattern else None
        id_columns = [c for c in columns if c[2] == 'id']
        seen = {category: set() for _i, _n, _k, category in id_columns}
        accounts = set()

        def collector(category):
            def collect(name):
                seen[category].add(name)
                return ''
            return collect

        collectors = {category: collector(category) for category in seen}
        for row in reader:
            for idx, _name, _kind, category in id_columns:
                rewrite(category, cell(row, idx), collectors[category])
            if pattern:
                accounts.add(cell(row, account_idx))

    # With --project-pattern, every new ID is numbered in random order. In
    # sorted order, the first account (or group) ID of each project would
    # follow the order of the real project numbers wherever a name holds one,
    # and the project column links those IDs to their project.
    new_counts = {}
    for category, names in seen.items():
        new_counts[category] = assign_ids(maps.setdefault(category, {}), category, names,
                                          shuffle=pattern is not None)

    # Project of each real account name, from the text the pattern captures.
    # Accounts that don't match have no project and get a blank cell.
    account_project = {}
    if pattern:
        accounts.discard('')
        for account in accounts:
            number = project_number(pattern, account)
            if number is not None:
                account_project[account] = number
        new_counts['project'] = assign_ids(
            maps.setdefault('project', {}), 'project',
            set(account_project.values()), shuffle=True)

    user_idx = next((c[0] for c in id_columns if c[3] == 'user'), None)
    jobname_idxs = [c[0] for c in columns if c[2] == 'jobname']

    # Pass 2: write the anonymized file, in the format its name gives.
    rows = 0
    out_header = header + [PROJECT_COLUMN] if pattern else header
    with open_table(input_path) as (header, reader), \
            table_writer(output_path, out_header) as writerow:
        for row in reader:
            original_user = cell(row, user_idx) if user_idx is not None else ''
            if pattern:
                number = account_project.get(cell(row, account_idx))
                project_id = maps['project'][number] if number is not None else ''
                # Short rows are padded so the project lands in its own column.
                row.extend([''] * (len(header) - len(row)))
            for idx, _name, _kind, category in id_columns:
                if idx < len(row):
                    row[idx] = rewrite(category, row[idx], maps[category].__getitem__)
            for idx in jobname_idxs:
                if idx >= len(row) or job_names_mode == 'keep':
                    continue
                if job_names_mode == 'hash' and row[idx]:
                    row[idx] = hash_job_name(mapping['hmac_key'], original_user, row[idx])
                else:
                    row[idx] = ''
            if pattern:
                row.append(project_id)
            writerow(row)
            rows += 1

    write_mapping(mapping_path, mapping)

    # Report what happened to every column.
    passed_through = []
    print('')
    print('Column handling:')
    for _idx, name, kind, category in columns:
        if kind == 'id':
            action = f"mapped to {PREFIXES[category]}_NNNN IDs"
        elif kind == 'jobname':
            action = {
                'drop': 'blanked',
                'hash': 'replaced with keyed per-user hash',
                'keep': 'PASSED THROUGH UNCHANGED (--job-names keep)',
            }[job_names_mode]
            if job_names_mode == 'keep':
                passed_through.append(name)
        elif kind == 'safe':
            action = 'passed through (times, counts or states)'
        else:
            action = 'PASSED THROUGH UNCHANGED - not reviewed'
            passed_through.append(name)
        print(f"  {name:25s} {action}")
    if pattern:
        print(f"  {PROJECT_COLUMN:25s} added: project_NNNN IDs from the account names")

    print('')
    print(f"Rows written: {rows}")
    for category in sorted(new_counts):
        print(f"  {category:12s} {len(maps[category]):6d} IDs in mapping "
              f"({new_counts[category]} new)")
    print('')
    if pattern:
        unmatched = len(accounts) - len(account_project)
        print(f"Projects: {len(set(account_project.values()))} in this file, from "
              f"{len(account_project)} of {len(accounts)} accounts")
        if unmatched:
            print(f"WARNING: {unmatched} of {len(accounts)} accounts did not match "
                  "--project-pattern; their rows have a blank project.")
        print('')
    if passed_through:
        print('WARNING: these columns were passed through unchanged and may contain '
              f"identifying data: {', '.join(passed_through)}")
        print('WARNING: review them, or remove them, before sharing the output.')
    else:
        print('No identifying columns were passed through. '
              'The anonymized file can be shared for analysis.')
    return 0


def main(argv):
    mode = argv[1] if len(argv) > 1 else ''
    try:
        if mode == 'check' and len(argv) == 3:
            return check(argv[2])
        if mode == 'run' and len(argv) == 6:
            if argv[5] not in ('drop', 'hash', 'keep'):
                raise AnonymizerError(f"Unknown --job-names mode: {argv[5]}")
            return run(argv[2], argv[3], argv[4], argv[5])
        err('internal usage: check <input> | run <input> <output> <mapping> <mode>')
        return 1
    except (AnonymizerError, TableError) as exc:
        err(str(exc))
        return 1
    except (OSError, csv.Error, UnicodeDecodeError) as exc:
        if os.environ.get('VERBOSE', '0') == '1':
            err(f"{type(exc).__name__}: {exc}")
        else:
            err('Could not read or write a file (set VERBOSE=1 for details).')
        return 1


if __name__ == '__main__':
    sys.exit(main(sys.argv))
