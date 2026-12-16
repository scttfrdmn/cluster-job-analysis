"""LSF job history: parse bhist -l (and bacct -l) output into the standard job CSV.

bhist -l prints a header line per job, then one line per event, each starting
with its time, then MEMORY USAGE and time summary sections:

    Job <1001>, Job Name <train>, User <alice>, Project <proj_a>, Command <run>
    Mon Jan 15 08:00:00: Submitted from host <login01>, to Queue <gpu>, CWD <$HO
                         ME>, 16 Task(s), Requested Resources <rusage[mem=65536]>;
    Mon Jan 15 08:05:12: Dispatched 16 Task(s) on Host(s) <16*gpu-node01>, ...;
    Mon Jan 15 10:20:30: Done successfully. The CPU time used is 8134.2 seconds;

    MEMORY USAGE:
    MAX MEM: 43 Gbytes;  AVG MEM: 30 Gbytes

    Summary of time in seconds spent in various states by  Mon Jan 15 10:20:31
      PEND     PSUSP    RUN      USUSP    SSUSP    UNKWN    TOTAL
      312      0        8118     0        0        0        8430
    ------------------------------------------------------------------------------

Lines are wrapped at 80 columns, often mid-word, and continue on lines
indented 21 spaces. Times carry a year only with LSB_DISPLAY_YEAR=Y. bacct -l
prints the same header and event lines, then an accounting table
(CPU_T WAIT TURNAROUND STATUS HOG_FACTOR MEM SWAP).
"""

import csv
import json
import os
import re
import sys
import tempfile
from collections import OrderedDict
from datetime import datetime, timedelta

from sjexport.common import ExportStats, FieldCoverage, debug_record

try:
    import sqlite3
except ImportError:  # a Python built without it: bacct is indexed in memory
    sqlite3 = None

VERBOSE = os.environ.get('VERBOSE', '0') == '1'
DEBUG   = os.environ.get('DEBUG',   '0') == '1'

FIELDNAMES = [
    'scheduler', 'scheduler_version',
    'user', 'group', 'account', 'job_id', 'job_name', 'queue',
    'cpus_req', 'mem_req', 'nodes', 'nodelist', 'submit_time',
    'start_time', 'end_time', 'exit_status', 'status',
    'mem_used', 'cpu_time_used', 'walltime_used',
    'qos', 'priority'
]

CONTINUATION = ' ' * 21
MONTHS = {name: number for number, name in enumerate(
    ('Jan', 'Feb', 'Mar', 'Apr', 'May', 'Jun', 'Jul', 'Aug', 'Sep', 'Oct', 'Nov', 'Dec'), 1)}
WEEKDAYS = {name: number for number, name in enumerate(
    ('Mon', 'Tue', 'Wed', 'Thu', 'Fri', 'Sat', 'Sun'))}

# "Mon Jan 15 08:00:00 2024", "Mon Jan  1 08:00:00", "Jan 15 08:00 2024"
LSF_TIME = (r'(?:[A-Z][a-z]{2} +)?[A-Z][a-z]{2} +\d{1,2} +\d{1,2}:\d\d(?::\d\d)?(?: +\d{4})?')
LSF_TIME_RE = re.compile(
    r'^(?:(?P<wday>[A-Z][a-z]{2}) +)?(?P<mon>[A-Z][a-z]{2}) +(?P<day>\d{1,2}) +'
    r'(?P<hour>\d{1,2}):(?P<minute>\d\d)(?::(?P<second>\d\d))?(?: +(?P<year>\d{4}))?$')
NUMERIC_DATE_FORMATS = ('%Y/%m/%d %H:%M:%S', '%Y-%m-%d %H:%M:%S')
LSF_NO_DATE = ('-', 'Not available', 'Unknown')
EVENT_RE = re.compile(r'^(' + LSF_TIME + r'): (.*)$')

JOB_ID_RE = re.compile(r'^Job <(\d+(?:\[\d+\])?)>')
# Header "Key <value>" pairs, by output column
HEADER_FIELDS = (('job_name', 'Job Name'), ('user', 'User'), ('account', 'Project'),
                 ('group', 'User Group'), ('qos', 'Service Class'), ('queue', 'Queue'),
                 ('status', 'Status'), ('priority', 'Job Priority'))
TASKS_RE = re.compile(r'\b(\d+) (?:Task\(s\)|Processors Requested)')
QUEUE_RE = re.compile(r'\bQueue <([^>]*)>')
HOST_RE = re.compile(r'<(?:\d+\*)?([^<>*\s]+)>')
RUSAGE_MEM_RE = re.compile(r'rusage\[[^\]]*?\bmem=(\d+(?:\.\d+)?)\s*([KMGTP]?B?)\b', re.I)
CPU_TIME_RE = re.compile(r'The CPU time used is (\d+(?:\.\d+)?) seconds')
EXIT_CODE_RE = re.compile(r'exit code (\d+)')
SAMPLED_MEM_RE = re.compile(r'\bMEM: (\d+(?:\.\d+)?\s*[KMGT]?bytes)')
TABLE_HEADER_RE = re.compile(r'^[A-Z][A-Z_]*$')


def guess_year(month, day, weekday, ref):
    """The latest year whose month/day is at most a week after ref and falls on weekday.

    weekday is 0 (Monday) to 6, or None when the time has no weekday. A
    weekday narrows a month and day to one year in 5 to 11, so this is right
    for jobs that ended in the export range.
    """
    latest = (ref + timedelta(days=7)).date()
    for year in range(latest.year, latest.year - 29, -1):
        try:
            candidate = datetime(year, month, day).date()
        except ValueError:  # 29 February in a common year
            continue
        if candidate <= latest and (weekday is None or candidate.weekday() == weekday):
            return year
    return None


def parse_lsf_date(value, ref=None):
    """Convert an LSF time to 'YYYY-MM-DD HH:MM:SS', or '' if it isn't one.

    Times without a year (bhist's default) get the latest year that fits,
    given ref, the end of the export range (default: now).
    """
    date_str = re.sub(r'\s+', ' ', (value or '').strip())
    if not date_str or date_str in LSF_NO_DATE:
        return ''
    for fmt in NUMERIC_DATE_FORMATS:
        try:
            return datetime.strptime(date_str, fmt).strftime('%Y-%m-%d %H:%M:%S')
        except ValueError:
            continue
    match = LSF_TIME_RE.match(date_str)
    if not match or match.group('mon') not in MONTHS:
        return ''
    month, day = MONTHS[match.group('mon')], int(match.group('day'))
    weekday = None
    if match.group('wday'):
        if match.group('wday') not in WEEKDAYS:
            return ''
        weekday = WEEKDAYS[match.group('wday')]
    if match.group('year'):
        year = int(match.group('year'))
    else:
        year = guess_year(month, day, weekday, ref or datetime.now())
        if year is None:
            return ''
    try:
        when = datetime(year, month, day, int(match.group('hour')), int(match.group('minute')),
                        int(match.group('second') or 0))
    except ValueError:
        return ''
    return when.strftime('%Y-%m-%d %H:%M:%S')


def lsf_mem_mb(value):
    """Convert an LSF memory value to whole MB, or '' if it has no number.

    bhist's "MAX MEM" looks like "44171 Mbytes" or "43.1 Gbytes"; bacct's MEM
    like "43G" or "0K". No unit means MB.
    """
    mem_match = re.match(r'(\d+(?:\.\d+)?)\s*([KMGT])?', (value or '').strip(), re.I)
    if not mem_match:
        return ''
    mem_value = float(mem_match.group(1))
    factor = {'K': 1 / 1024, 'M': 1, 'G': 1024, 'T': 1024 * 1024}[(mem_match.group(2) or 'M').upper()]
    return str(int(mem_value * factor))


def unwrap_lines(lines):
    """Yield bhist's lines with each wrapped line joined back into one.

    bhist breaks lines at 80 columns, even mid-word, and indents the rest 21
    spaces, so the indent is dropped and nothing is put in its place.
    """
    current = None
    for raw in lines:
        line = raw.rstrip('\r\n')
        if current is not None and line.startswith(CONTINUATION):
            current += line[len(CONTINUATION):]
            continue
        if current is not None:
            yield current.rstrip()
        current = line
    if current is not None:
        yield current.rstrip()


def parse_job_header(line):
    """Start a record from a "Job <1001>, Job Name <x>, User <alice>, ..." line, or return None."""
    match = JOB_ID_RE.match(line)
    if not match:
        return None
    record = {'job_id': match.group(1)}
    # The command can hold anything, "<" and ">" included, so stop there.
    fields = line.split(', Command <', 1)[0]
    for column, key in HEADER_FIELDS:
        found = re.search(r'(?:^|, )' + re.escape(key) + r' <([^>]*)>', fields)
        if found:
            record[column] = found.group(1)
    return record


def rusage_mem(res_req):
    """The mem= value of a resource requirement's rusage[] section, as written ('4096', '4GB'), or ''."""
    match = RUSAGE_MEM_RE.search(res_req)
    if not match:
        return ''
    number = match.group(1)
    if '.' in number and float(number) == int(float(number)):
        number = str(int(float(number)))
    return number + match.group(2).upper()


def ordered_hosts(text):
    """Host names in "<4*node1> <node2>" or "<node1> <node1>" lists, in order, each once."""
    hosts = []
    for host in HOST_RE.findall(text):
        if host not in hosts:
            hosts.append(host)
    return hosts


def apply_event(record, when, what, ref=None):
    """Apply one timed event line ("Submitted from host ...", "Done successfully. ...") to the record."""
    time = parse_lsf_date(when, ref)
    if what.startswith('Submitted from host'):
        record['submit_time'] = time
        queue = QUEUE_RE.search(what)
        if queue:
            record['queue'] = queue.group(1)
        tasks = TASKS_RE.search(what)
        if tasks:
            record['cpus_req'] = tasks.group(1)
        requested = what.find('Requested Resources <')
        if requested >= 0 and rusage_mem(what[requested:]):
            record['mem_req'] = rusage_mem(what[requested:])
    elif what.startswith('Dispatched'):
        record['start_time'] = time  # a requeued job's last dispatch is the run that ended
        hosts = ordered_hosts(what.split(', Effective RES_REQ', 1)[0].split(', Allocated', 1)[0])
        if hosts:
            record['nodelist'] = ','.join(hosts)
            record['nodes'] = str(len(hosts))
        effective = what.find('Effective RES_REQ <')
        if effective >= 0 and rusage_mem(what[effective:]):
            record['_effective_mem_req'] = rusage_mem(what[effective:])
    elif what.startswith('Switched to Queue'):
        queue = QUEUE_RE.search(what)
        if queue:
            record['queue'] = queue.group(1)
    elif what.startswith('Done successfully'):
        record.update(status='DONE', exit_status='0', end_time=time)
    elif what.startswith('Exited'):
        code = EXIT_CODE_RE.search(what)
        record.update(status='EXIT', exit_status=code.group(1) if code else '', end_time=time)
    elif what.startswith('Completed <'):
        record['status'] = 'DONE' if what.startswith('Completed <done>') else 'EXIT'
        record['end_time'] = time

    cpu = CPU_TIME_RE.search(what)
    if cpu:
        record['cpu_time_used'] = str(float(cpu.group(1)))
    sampled = SAMPLED_MEM_RE.search(what)
    if sampled and what.startswith('Resource usage collected'):
        mem_mb = lsf_mem_mb(sampled.group(1))
        if mem_mb and int(mem_mb) > int(record.get('_sampled_mem', '0')):
            record['_sampled_mem'] = mem_mb


def apply_table(record, table):
    """Use the time summary (PEND ... RUN ... TOTAL) or bacct's accounting table.

    The table only fills in what the events left blank.
    """
    if table.get('RUN', '').isdigit():
        record.setdefault('walltime_used', table['RUN'])
    if re.match(r'^\d+(\.\d+)?$', table.get('CPU_T', '')):
        record.setdefault('cpu_time_used', str(float(table['CPU_T'])))
    if table.get('MEM') and lsf_mem_mb(table['MEM']):
        record.setdefault('mem_used', lsf_mem_mb(table['MEM']))
    if table.get('STATUS') in ('done', 'exit'):
        record.setdefault('status', table['STATUS'].upper())


def finish_record(record):
    """Fill what is still blank from second-best sources, then drop the working keys."""
    if not record.get('mem_req') and record.get('_effective_mem_req'):
        record['mem_req'] = record['_effective_mem_req']
    if not record.get('mem_used') and record.get('_sampled_mem'):
        record['mem_used'] = record['_sampled_mem']
    return {k: v for k, v in record.items() if not k.startswith('_')}


def parse_bhist_records(lines, ref=None):
    """Parse bhist -l or bacct -l output into a list of records (see iter_bhist_records)."""
    return list(iter_bhist_records(lines, ref))


def iter_bhist_records(lines, ref=None):
    """Yield one record dict per job from bhist -l or bacct -l output, as it is read.

    ref is the end of the export range, for times printed without a year.
    """
    current = None
    table_header = None
    for line in unwrap_lines(lines):
        header = parse_job_header(line)
        if header is not None:
            if current is not None:
                yield finish_record(current)
            current, table_header = header, None
            continue
        if line.startswith('-----'):
            if current is not None:
                yield finish_record(current)
            current, table_header = None, None
            continue
        if current is None:
            continue  # bacct's preamble and SUMMARY, error messages

        event = EVENT_RE.match(line)
        if event:
            apply_event(current, event.group(1), event.group(2), ref)
            continue
        if 'MAX MEM:' in line:
            mem_mb = lsf_mem_mb(line.split('MAX MEM:', 1)[1])
            if mem_mb:
                current['mem_used'] = mem_mb
            continue
        tokens = line.split()
        if table_header is not None and len(tokens) == len(table_header):
            apply_table(current, dict(zip(table_header, tokens)))
            table_header = None
        elif len(tokens) >= 3 and all(TABLE_HEADER_RE.match(t) for t in tokens):
            table_header = tokens
    if current is not None:
        yield finish_record(current)


def fill_blanks(record, other):
    """Copy into record each value other has and record lacks."""
    for key, value in other.items():
        if value and not record.get(key):
            record[key] = value


class MemoryIndex:
    """bacct records by job ID, in bacct's order; a repeated ID fills the first one's blanks."""

    def __init__(self, acct_records=()):
        self.by_id = OrderedDict()
        for acct in acct_records:
            if acct['job_id'] in self.by_id:
                fill_blanks(self.by_id[acct['job_id']], acct)
            else:
                self.by_id[acct['job_id']] = acct

    def __len__(self):
        return len(self.by_id)

    def pop(self, job_id):
        """The record for job_id, removed from the index, or None."""
        return self.by_id.pop(job_id, None)

    def drain(self):
        """Yield the records not popped, in bacct's order, and empty the index."""
        while self.by_id:
            yield self.by_id.popitem(last=False)[1]

    def close(self):
        self.by_id.clear()


def compact(record):
    """A record as JSON, without its blank values: only values fill blanks."""
    return json.dumps({k: v for k, v in record.items() if v or k == 'job_id'},
                      separators=(',', ':'))


class SqliteIndex:
    """A MemoryIndex kept in a temporary SQLite file, so memory stays flat.

    bacct prints a record for every job in the range; held as dicts they take
    over 1 KB each, so a million jobs would need more than a gigabyte. The
    file is owner-only (mkstemp) and close() removes it.
    """

    def __init__(self, acct_records=(), directory=None):
        fd, self.path = tempfile.mkstemp(prefix='sje-bacct-', suffix='.db', dir=directory)
        os.close(fd)
        self.db = sqlite3.connect(self.path)
        self.count = 0
        try:
            # A scratch file: no journal and no syncing, since nothing needs to
            # survive a crash, and a bounded page cache (64 MB), which holds
            # the whole index for about 100K jobs
            self.db.execute('PRAGMA journal_mode = OFF')
            self.db.execute('PRAGMA synchronous = OFF')
            self.db.execute('PRAGMA cache_size = -65536')
            self.db.execute('CREATE TABLE acct (job_id TEXT PRIMARY KEY, seq INTEGER, data TEXT)')
            with self.db:
                for seq, acct in enumerate(acct_records):
                    if self.db.execute('INSERT OR IGNORE INTO acct VALUES (?, ?, ?)',
                                       (acct['job_id'], seq, compact(acct))).rowcount:
                        self.count += 1
                        continue
                    # A repeated job: fill the first record's blanks, keep its place
                    first_seq, data = self.db.execute(
                        'SELECT seq, data FROM acct WHERE job_id = ?', (acct['job_id'],)).fetchone()
                    first = json.loads(data)
                    fill_blanks(first, acct)
                    self.db.execute('UPDATE acct SET data = ? WHERE job_id = ? AND seq = ?',
                                    (compact(first), acct['job_id'], first_seq))
        except BaseException:
            self.close()
            raise

    def __len__(self):
        return self.count

    def pop(self, job_id):
        row = self.db.execute('SELECT data FROM acct WHERE job_id = ?', (job_id,)).fetchone()
        if row is None:
            return None
        self.db.execute('DELETE FROM acct WHERE job_id = ?', (job_id,))
        self.count -= 1
        return json.loads(row[0])

    def drain(self):
        for (data,) in self.db.execute('SELECT data FROM acct ORDER BY seq').fetchall():
            yield json.loads(data)
        self.db.execute('DELETE FROM acct')
        self.count = 0

    def close(self):
        if self.db is not None:
            self.db.close()
            self.db = None
        if os.path.exists(self.path):
            os.unlink(self.path)


def index_accounting(acct_records, on_disk=False):
    """An index of bacct records for iter_merged: on disk (SqliteIndex) if asked and possible."""
    if on_disk and sqlite3 is not None:
        return SqliteIndex(acct_records)
    return MemoryIndex(acct_records)


def iter_merged(records, acct_index):
    """Yield the bhist records with blanks filled from bacct's, then the jobs only bacct has.

    acct_index (from index_accounting) is emptied as it goes. bhist's records
    stream through.
    """
    for record in records:
        acct = acct_index.pop(record['job_id'])
        if acct is not None:
            fill_blanks(record, acct)
        yield record
    yield from acct_index.drain()


def merge_accounting(records, acct_records):
    """Fill blanks in the bhist records from bacct's, and add the jobs only bacct has."""
    return list(iter_merged(records, index_accounting(acct_records)))


def range_end(value):
    """The export's end date (YYYY/MM/DD, end of that day), or now when not given."""
    try:
        return datetime.strptime(value, '%Y/%m/%d') + timedelta(days=1)
    except (TypeError, ValueError):
        return datetime.now()


def job_output_row(rec, scheduler, scheduler_version):
    """Turn a parsed record into a CSV row with every column in FIELDNAMES."""
    row = {k: rec.get(k, '') for k in FIELDNAMES}
    row['scheduler'] = scheduler
    row['scheduler_version'] = scheduler_version
    # Values the scheduler didn't report stay blank (#25).
    return row


if __name__ == '__main__':
    temp_file = sys.argv[1]
    bacct_file = sys.argv[2] if len(sys.argv) > 2 else None
    output_file = sys.argv[3]
    have_bacct = sys.argv[4] == 'true' if len(sys.argv) > 4 else False
    scheduler = sys.argv[5] if len(sys.argv) > 5 else 'lsf'
    scheduler_version = sys.argv[6] if len(sys.argv) > 6 else 'unknown'
    ref = range_end(sys.argv[7] if len(sys.argv) > 7 else None)

    # bacct is read first and indexed by job, on disk; bhist's records then
    # stream through, each written as it is read.
    acct_index = MemoryIndex()
    if have_bacct and bacct_file:
        print("Parsing bacct output for resource usage...", file=sys.stderr)
        with open(bacct_file) as f:
            acct_index = index_accounting(iter_bhist_records(f, ref), on_disk=True)
    acct_count = len(acct_index)

    print("Parsing bhist output...", file=sys.stderr)
    coverage = FieldCoverage(FIELDNAMES)
    stats = ExportStats()
    sparse_count = 0
    seen = {'bhist': 0}

    def counted(records):
        for record in records:
            seen['bhist'] += 1
            yield record

    try:
        with open(temp_file) as f, open(output_file, 'w', newline='') as csvfile:
            writer = csv.DictWriter(csvfile, fieldnames=FIELDNAMES)
            writer.writeheader()
            for rec in iter_merged(counted(iter_bhist_records(f, ref)), acct_index):
                row = job_output_row(rec, scheduler, scheduler_version)
                # Warn if key timing fields are all empty — likely an unrecognised bhist format
                if not row['submit_time'] and not row['start_time'] and not row['end_time']:
                    sparse_count += 1
                if DEBUG:
                    debug_record(scheduler, row['job_id'], row, FIELDNAMES)
                writer.writerow(row)
                coverage.add(row)
                stats.add(row)
    finally:
        acct_index.close()

    print(f"Parsed {seen['bhist']} job records from bhist", file=sys.stderr)
    if have_bacct and bacct_file:
        print(f"Read {acct_count} bacct records; {coverage.records - seen['bhist']} jobs "
              "were only in bacct", file=sys.stderr)
    if sparse_count:
        print(f"Warning: {sparse_count}/{coverage.records} records have no time fields — "
              "bhist field names may differ from expected. Check scheduler version.",
              file=sys.stderr)
    coverage.report()
    print(f"Wrote {coverage.records} records to {output_file}", file=sys.stderr)
    stats.report()
