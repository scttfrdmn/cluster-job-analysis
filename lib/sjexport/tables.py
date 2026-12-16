"""Read and write the exporters' tables as CSV, JSON or JSON Lines.

The format comes from the file name: .json is one JSON array of objects,
.jsonl is one object per line, and anything else is CSV. In JSON, a blank
CSV cell (not reported) is null; every other value is the CSV text, so
nothing is converted or guessed. Use JSON Lines for large exports: it is
read and written a line at a time, while a .json file is read whole.
"""

import csv
import json
from contextlib import contextmanager

FORMATS = ('csv', 'json', 'jsonl')


class TableError(Exception):
    """A file that isn't a table these tools can read."""


def table_format(path):
    """'json', 'jsonl' or 'csv', from the file name."""
    lower = path.lower()
    if lower.endswith('.jsonl'):
        return 'jsonl'
    if lower.endswith('.json'):
        return 'json'
    return 'csv'


def cell_text(value):
    """A JSON value as table text: null is blank, strings as they are, others as JSON."""
    if value is None:
        return ''
    if isinstance(value, str):
        return value
    return json.dumps(value)


def record_rows(records, where):
    """(header, rows) from JSON objects; the first object's keys are the columns."""
    records = iter(records)
    first = next(records, None)
    if first is None:
        return None, iter(())
    if not isinstance(first, dict):
        raise TableError(f'{where}: expected JSON objects, one per job or host')
    header = list(first)

    def rows():
        yield [cell_text(first.get(k)) for k in header]
        for number, record in enumerate(records, 2):
            if not isinstance(record, dict) or set(record) - set(header):
                raise TableError(f'{where}: record {number} has columns the first one lacks')
            yield [cell_text(record.get(k)) for k in header]
    return header, rows()


@contextmanager
def open_table(path, errors='strict'):
    """Open a table: yields (header, rows), header None if the file is empty.

    Rows are lists of strings in header order.
    """
    fmt = table_format(path)
    with open(path, newline='', encoding='utf-8', errors=errors) as fh:
        if fmt == 'csv':
            reader = csv.reader(fh)
            yield next(reader, None), reader
        elif fmt == 'jsonl':
            def lines():
                for number, line in enumerate(fh, 1):
                    if line.strip():
                        try:
                            yield json.loads(line)
                        except ValueError:
                            raise TableError(f'{path}: line {number} is not JSON') from None
            yield record_rows(lines(), path)
        else:
            try:
                data = json.load(fh)
            except ValueError:
                raise TableError(f'{path}: not valid JSON') from None
            if not isinstance(data, list):
                raise TableError(f'{path}: expected a JSON array of objects')
            yield record_rows(data, path)


@contextmanager
def table_writer(path, header):
    """Write a table in the format its name gives: yields write(row)."""
    fmt = table_format(path)
    with open(path, 'w', newline='', encoding='utf-8') as out:
        if fmt == 'csv':
            writer = csv.writer(out)
            writer.writerow(header)
            yield writer.writerow
            return

        def record(row):
            return {k: (v if v != '' else None) for k, v in zip(header, row)}

        if fmt == 'jsonl':
            yield lambda row: out.write(json.dumps(record(row)) + '\n')
            return

        state = {'first': True}

        def write(row):
            out.write('[\n' if state['first'] else ',\n')
            state['first'] = False
            out.write(json.dumps(record(row)))

        yield write
        out.write('[]\n' if state['first'] else '\n]\n')
