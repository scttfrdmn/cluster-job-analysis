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


def field_coverage_summary(records, fieldnames):
    """Print the share of records with a value in each field."""
    n = len(records)
    if n == 0:
        return
    print(f"\nField coverage ({n} records):", file=sys.stderr)
    for f in fieldnames:
        if f in ('scheduler', 'scheduler_version'):
            continue
        count = sum(1 for r in records if r.get(f))
        pct = count * 100 // n
        flag = ' ← empty' if count == 0 else (' ← partial' if pct < 50 else '')
        print(f"  {f:25s} {pct:3d}%{flag}", file=sys.stderr)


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
