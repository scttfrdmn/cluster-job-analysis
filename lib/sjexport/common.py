"""Helpers shared by the job exporters."""
import sys


def debug_record(scheduler, job_id, record, fieldnames):
    """Print which fields of one record are filled, for DEBUG=1."""
    empty = [f for f in fieldnames if not record.get(f)]
    filled = [f for f in fieldnames if record.get(f)]
    print(f"DEBUG [{scheduler}] job {job_id}: "
          f"{len(filled)}/{len(fieldnames)} fields populated", file=sys.stderr)
    if empty:
        print(f"  Empty: {', '.join(empty)}", file=sys.stderr)


class FieldCoverage:
    """How many records have a value in each field, counted as they are written.

    Lets an exporter stream its records instead of holding them all to count.
    """

    def __init__(self, fieldnames):
        self.fieldnames = list(fieldnames)
        self.counts = dict.fromkeys(self.fieldnames, 0)
        self.records = 0

    def add(self, record):
        self.records += 1
        for f in self.fieldnames:
            if record.get(f):
                self.counts[f] += 1

    def report(self):
        """Print the share of records with a value in each field."""
        n = self.records
        if n == 0:
            return
        print(f"\nField coverage ({n} records):", file=sys.stderr)
        for f in self.fieldnames:
            if f in ('scheduler', 'scheduler_version'):
                continue
            count = self.counts[f]
            pct = count * 100 // n
            flag = ' ← empty' if count == 0 else (' ← partial' if pct < 50 else '')
            print(f"  {f:25s} {pct:3d}%{flag}", file=sys.stderr)


def field_coverage_summary(records, fieldnames):
    """Print the share of records with a value in each field."""
    coverage = FieldCoverage(fieldnames)
    for record in records:
        coverage.add(record)
    coverage.report()


class ExportStats:
    """Jobs, distinct users, groups, queues and PEs, and the submit date range,
    counted as records are written."""

    def __init__(self):
        self.jobs = 0
        self.pe_jobs = 0
        self.distinct = {'user': set(), 'group': set(), 'queue': set(), 'pe_name': set()}
        self.first = self.last = None

    def add(self, record):
        self.jobs += 1
        for key, seen in self.distinct.items():
            if record.get(key):
                seen.add(record[key])
        if record.get('pe_name'):
            self.pe_jobs += 1
        submitted = record.get('submit_time')
        if submitted:
            if self.first is None or submitted < self.first:
                self.first = submitted
            if self.last is None or submitted > self.last:
                self.last = submitted

    def report(self):
        """Print the EXPORT STATISTICS block."""
        print("\n" + "=" * 80, file=sys.stderr)
        print("EXPORT STATISTICS", file=sys.stderr)
        print("=" * 80, file=sys.stderr)
        print(f"\nJobs exported: {self.jobs:,}", file=sys.stderr)
        print(f"Unique users: {len(self.distinct['user']):,}", file=sys.stderr)
        print(f"Unique groups: {len(self.distinct['group']):,}", file=sys.stderr)
        print(f"Unique queues: {len(self.distinct['queue']):,}", file=sys.stderr)
        if self.pe_jobs:
            print(f"PE jobs: {self.pe_jobs:,} ({self.pe_jobs * 100 // self.jobs}%)", file=sys.stderr)
            print(f"Unique PEs: {len(self.distinct['pe_name']):,}", file=sys.stderr)
        if self.first is not None:
            print(f"Date range: {self.first[:10]} to {self.last[:10]}", file=sys.stderr)
        print(file=sys.stderr)


def parse_xml_file(path):
    """Parse a scheduler's XML output (qhost -xml) and return the root element.

    Scheduler XML never has a DTD. Refusing any document with one rules out
    entity expansion attacks (billion laughs, external entities), which is the
    risk in parsing XML with the standard library.
    """
    import xml.etree.ElementTree as ET  # nosec B405 - no DTD is accepted, see below

    with open(path, 'rb') as fh:
        data = fh.read()
    lowered = data.lower()
    if b'<!doctype' in lowered or b'<!entity' in lowered:
        raise ValueError(f"{path}: XML with a DTD or entity declarations is not accepted")
    return ET.fromstring(data)  # nosec B314 - DTDs and entities are rejected above
