#!/bin/bash
#
# Cluster Job Data Anonymization Script
#
# Replaces identifying values in exported job and cluster CSV files with
# stable anonymous IDs, so the data can be shared for analysis.
#
# - Users, groups, accounts, partitions, queues, QoS, reservations, parallel
#   environments and hosts are replaced with IDs such as user_0001.
# - Free-text job names are blanked by default (see --job-names).
# - IDs are stored in a JSON mapping file. Passing the same mapping file on
#   later runs reuses its IDs, so the same name gets the same ID across files
#   and export periods.
# - Host lists such as node[001-004,007] are expanded and each host is mapped,
#   so a host gets the same ID whether it appears alone or in a list.
#
# Usage: ./anonymize_cluster_data.sh [options] input.csv output.csv [mapping_file]
#

set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
# shellcheck source=validation.sh
source "${SCRIPT_DIR}/validation.sh"
# shellcheck source=security_logging.sh
source "${SCRIPT_DIR}/security_logging.sh"

# Color output
RED='\033[0;31m'
GREEN='\033[0;32m'
YELLOW='\033[1;33m'
NC='\033[0m' # No Color

say_info() {
    echo -e "${GREEN}[INFO]${NC} $1"
}

say_warn() {
    echo -e "${YELLOW}[WARN]${NC} $1"
}

say_error() {
    echo -e "${RED}[ERROR]${NC} $1" >&2
}

usage() {
    local exit_code="${1:-1}"
    cat << EOF
Usage: $0 [options] <input_csv> <output_csv> [mapping_file]

Anonymizes identifying values in cluster job and configuration CSV files.

Arguments:
  input_csv      Input CSV file from one of the export scripts
  output_csv     Output CSV file with anonymized data
  mapping_file   JSON file holding the real-name to ID mappings
                 (default: mapping_secure.txt). If the file exists, its IDs
                 are reused and new names are added to it.

Options:
  --job-names MODE   How to handle job names (default: drop)
                       drop  blank the column
                       hash  replace with a keyed per-user hash (job_<hex>),
                             so repeated runs of one job can still be linked
                       keep  pass job names through unchanged (not anonymized)
  --yes, -y          Continue without asking if the data check finds problems
  --help, -h         Show this help

Columns anonymized (matched by header name, case-insensitive):
  user, uid, username            -> user_0001, ...
  group, gid, groupname          -> group_0001, ...
  account                        -> account_0001, ...
  partition / queue / qos        -> partition_0001 / queue_0001 / qos_0001
  reservation, pe_name           -> reservation_0001, pe_0001
  hostname, nodename, nodelist,
  host, node, exec_host          -> node_0001, ... (host lists are expanded)
  job_name, jobname              -> blank (see --job-names)

Columns known not to identify anyone (times, counts, states) pass through.
Any other column also passes through unchanged and is reported as
unreviewed; check it before sharing the output.

Example:
  $0 jobs_jan.csv jobs_jan_anon.csv mappings.txt
  $0 jobs_feb.csv jobs_feb_anon.csv mappings.txt   # same IDs as January

Security Notes:
  - The mapping file allows de-anonymization. Keep it SECURE and RESTRICTED.
  - It is written with permissions 600. Do not share it with the data.
EOF
    exit "${exit_code}"
}

# Embedded Python that does all CSV handling.
#   anonymizer_py check <input_csv>
#   anonymizer_py run <input_csv> <output_csv> <mapping_file> <job_names_mode>
anonymizer_py() {
python3 - "$@" << 'PYTHON_EOF'
import csv
import hashlib
import hmac
import json
import os
import re
import secrets
import sys
import tempfile
from itertools import islice, product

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
}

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
    'memory', 'memory_mb', 'mem_total', 'mem_total_mb', 'max_jobs',
    'max_slots', 'num_proc', 'ncores', 'ncpus', 'nthreads', 'load_avg',
    'model', 'type', 'arch', 'gres', 'cpuallocation',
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


def assign_ids(category_map, category, names):
    """Give each new name the next free ID, in sorted order. Returns the count."""
    used = [int(m.group(1)) for m in (ID_PATTERN.match(v) for v in category_map.values()) if m]
    next_id = max(used, default=0) + 1
    new_names = sorted(n for n in names if n not in category_map)
    for name in new_names:
        category_map[name] = f"{PREFIXES[category]}_{next_id:04d}"
        next_id += 1
    return len(new_names)


def hash_job_name(key_hex, user, name):
    message = (user + '\0' + name).encode('utf-8')
    digest = hmac.new(bytes.fromhex(key_hex), message, hashlib.sha256).hexdigest()
    return 'job_' + digest[:16]


# ---------------------------------------------------------------------------
# Modes
# ---------------------------------------------------------------------------

def check(input_path):
    """Detect columns and sample the data. Exit 0 if fine, 2 on warnings."""
    with open(input_path, newline='', encoding='utf-8', errors='replace') as fh:
        reader = csv.reader(fh)
        header = next(reader, None)
        if not header:
            raise AnonymizerError('Input file is empty.')
        columns = classify(header)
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
    mapping = load_mapping(mapping_path)
    maps = mapping['maps']

    # Pass 1: collect every name, so IDs can be assigned in sorted order
    # rather than in order of appearance.
    with open(input_path, newline='', encoding='utf-8') as fh:
        reader = csv.reader(fh)
        header = next(reader, None)
        if not header:
            raise AnonymizerError('Input file is empty.')
        columns = classify(header)
        id_columns = [c for c in columns if c[2] == 'id']
        seen = {category: set() for _i, _n, _k, category in id_columns}

        def collector(category):
            def collect(name):
                seen[category].add(name)
                return ''
            return collect

        collectors = {category: collector(category) for category in seen}
        for row in reader:
            for idx, _name, _kind, category in id_columns:
                rewrite(category, cell(row, idx), collectors[category])

    new_counts = {}
    for category, names in seen.items():
        new_counts[category] = assign_ids(maps.setdefault(category, {}), category, names)

    user_idx = next((c[0] for c in id_columns if c[3] == 'user'), None)
    jobname_idxs = [c[0] for c in columns if c[2] == 'jobname']

    # Pass 2: write the anonymized file.
    rows = 0
    with open(input_path, newline='', encoding='utf-8') as fh, \
            open(output_path, 'w', newline='', encoding='utf-8') as out:
        reader = csv.reader(fh)
        writer = csv.writer(out)
        writer.writerow(next(reader))
        for row in reader:
            original_user = cell(row, user_idx) if user_idx is not None else ''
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
            writer.writerow(row)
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

    print('')
    print(f"Rows written: {rows}")
    for category in sorted(seen):
        print(f"  {category:12s} {len(maps[category]):6d} IDs in mapping "
              f"({new_counts[category]} new)")
    print('')
    if passed_through:
        print('WARNING: these columns were passed through unchanged and may contain '
              f"identifying data: {', '.join(passed_through)}")
        print('WARNING: review them, or remove them, before sharing the output.')
    else:
        print('No identifying columns were passed through. '
              'The anonymized CSV can be shared for analysis.')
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
    except AnonymizerError as exc:
        err(str(exc))
        return 1
    except (OSError, csv.Error, UnicodeDecodeError) as exc:
        if os.environ.get('VERBOSE', '0') == '1':
            err(f"{type(exc).__name__}: {exc}")
        else:
            err('Could not read or write a file (set VERBOSE=1 for details).')
        return 1


sys.exit(main(sys.argv))
PYTHON_EOF
}

# ---------------------------------------------------------------------------
# Arguments
# ---------------------------------------------------------------------------

JOB_NAMES_MODE="drop"
ASSUME_YES=0
POSITIONAL=()

while [[ $# -gt 0 ]]; do
    case "$1" in
        --job-names)
            if [[ $# -lt 2 ]]; then
                say_error "--job-names needs a value: drop, hash or keep"
                usage 1
            fi
            JOB_NAMES_MODE="$2"
            shift 2
            ;;
        --job-names=*)
            JOB_NAMES_MODE="${1#*=}"
            shift
            ;;
        --yes|-y)
            ASSUME_YES=1
            shift
            ;;
        --help|-h)
            usage 0
            ;;
        --)
            shift
            POSITIONAL+=("$@")
            break
            ;;
        -*)
            say_error "Unknown option: $1"
            usage 1
            ;;
        *)
            POSITIONAL+=("$1")
            shift
            ;;
    esac
done

if [[ ${#POSITIONAL[@]} -lt 2 ]] || [[ ${#POSITIONAL[@]} -gt 3 ]]; then
    say_error "Expected an input CSV, an output CSV and optionally a mapping file"
    usage 1
fi

case "${JOB_NAMES_MODE}" in
    drop|hash|keep) ;;
    *)
        say_error "Unknown --job-names mode '${JOB_NAMES_MODE}' (expected drop, hash or keep)"
        exit 1
        ;;
esac

INPUT_CSV="${POSITIONAL[0]}"
OUTPUT_CSV="${POSITIONAL[1]}"
MAPPING_FILE="${POSITIONAL[2]:-mapping_secure.txt}"

for path in "${INPUT_CSV}" "${OUTPUT_CSV}" "${MAPPING_FILE}"; do
    if ! validate_file_path "${path}" 2>/dev/null; then
        log_validation_failure "file_path" "${path}"
        say_error "Path contains directory traversal: ${path}"
        exit 1
    fi
done

if ! validate_readable_file "${INPUT_CSV}" 2>/dev/null; then
    log_file_access "read" "${INPUT_CSV}" "failed"
    say_error "Input file not found or not readable: ${INPUT_CSV}"
    exit 1
fi

say_info "Starting anonymization process..."
say_info "Input file: ${INPUT_CSV}"
say_info "Output file: ${OUTPUT_CSV}"
say_info "Mapping file: ${MAPPING_FILE}"
if [[ -s "${MAPPING_FILE}" ]]; then
    say_info "Reusing IDs from the existing mapping file"
fi

# ---------------------------------------------------------------------------
# Check the data, then anonymize
# ---------------------------------------------------------------------------

say_info "Detecting columns and checking sample data..."
# The exit status is inspected below, so the function runs in a condition.
# shellcheck disable=SC2310
if anonymizer_py check "${INPUT_CSV}"; then
    check_rc=0
else
    check_rc=$?
fi

if [[ "${check_rc}" -eq 2 ]]; then
    say_warn "The data check found problems (see above)"
    if [[ "${ASSUME_YES}" -eq 1 ]]; then
        say_info "Continuing because --yes was given"
    elif [[ -t 0 ]]; then
        read -r -p "Continue with anonymization anyway? (yes/no): " confirm
        if [[ "${confirm}" != "yes" ]]; then
            say_error "Anonymization cancelled"
            exit 1
        fi
        say_info "User confirmed to continue despite warnings"
    else
        say_error "Not running interactively; re-run with --yes to continue anyway"
        exit 1
    fi
elif [[ "${check_rc}" -ne 0 ]]; then
    exit 1
fi

say_info "Processing CSV file..."
# shellcheck disable=SC2310
if ! anonymizer_py run "${INPUT_CSV}" "${OUTPUT_CSV}" "${MAPPING_FILE}" "${JOB_NAMES_MODE}"; then
    say_error "Anonymization failed"
    exit 1
fi

chmod 600 "${MAPPING_FILE}"
say_info "Mapping file written with restricted permissions (600)"

OUTPUT_ROWS=$(tail -n +2 "${OUTPUT_CSV}" | wc -l | tr -d ' ')
log_anonymization "${INPUT_CSV}" "${OUTPUT_CSV}" "${OUTPUT_ROWS}"

echo ""
say_warn "SECURITY REMINDER:"
say_warn "  1. The mapping file (${MAPPING_FILE}) allows de-anonymization"
say_warn "  2. Keep it admin-only (it is written with chmod 600)"
say_warn "  3. Reuse the same mapping file for files you want to join"
say_warn "  4. Consider encrypting it when not in use: gpg -c ${MAPPING_FILE}"
say_warn "  5. Do NOT share the mapping file with the anonymized data"

echo ""
say_info "Sample of anonymized data (first 5 rows):"
head -n 6 "${OUTPUT_CSV}"

exit 0
