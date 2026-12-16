"""sjexport.tables: CSV, JSON and JSON Lines tables."""
import json
import os
import tempfile
import unittest

from sjexport.tables import (
    TableError,
    cell_text,
    open_table,
    record_rows,
    table_format,
    table_writer,
)

HEADER = ['job_id', 'user', 'mem_used', 'note']
ROWS = [['1', 'alice', '512', 'a, "quoted"\nvalue'], ['2', 'bob', '', '']]


class TablesTestCase(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)

    def path(self, name):
        return os.path.join(self.tmp.name, name)

    def write(self, name, text):
        with open(self.path(name), 'w', encoding='utf-8', newline='') as fh:
            fh.write(text)
        return self.path(name)

    def read(self, path):
        with open_table(path) as (header, rows):
            return header, [list(r) for r in rows]

    def write_table(self, name, header=HEADER, rows=ROWS):
        with table_writer(self.path(name), header) as write:
            for row in rows:
                write(row)
        return self.path(name)


class FormatTest(TablesTestCase):
    def test_format_from_name(self):
        self.assertEqual(table_format('a.JSONL'), 'jsonl')
        self.assertEqual(table_format('a.json'), 'json')
        self.assertEqual(table_format('a.csv'), 'csv')
        self.assertEqual(table_format('a.txt'), 'csv')

    def test_cell_text(self):
        self.assertEqual(cell_text(None), '')
        self.assertEqual(cell_text('x'), 'x')
        self.assertEqual(cell_text(3), '3')
        self.assertEqual(cell_text(True), 'true')
        self.assertEqual(cell_text([1, 'a']), '[1, "a"]')


class RoundTripTest(TablesTestCase):
    def test_each_format_round_trips(self):
        for ext in ('csv', 'json', 'jsonl'):
            with self.subTest(ext=ext):
                path = self.write_table('t.' + ext)
                self.assertEqual(self.read(path), (HEADER, ROWS))

    def test_blank_cells_are_null_in_json(self):
        path = self.write_table('t.jsonl')
        with open(path, encoding='utf-8') as fh:
            records = [json.loads(line) for line in fh]
        self.assertEqual(records[1], {'job_id': '2', 'user': 'bob', 'mem_used': None, 'note': None})
        self.assertEqual(records[0]['mem_used'], '512')  # text stays text: nothing is guessed

    def test_json_is_one_array(self):
        path = self.write_table('t.json')
        with open(path, encoding='utf-8') as fh:
            data = json.load(fh)
        self.assertEqual([r['user'] for r in data], ['alice', 'bob'])

    def test_empty_tables(self):
        for ext in ('json', 'jsonl'):
            with self.subTest(ext=ext):
                path = self.write_table('e.' + ext, rows=[])
                self.assertEqual(self.read(path), (None, []))
        with open(self.path('e.json'), encoding='utf-8') as fh:
            self.assertEqual(json.load(fh), [])
        self.assertEqual(self.read(self.write('empty.csv', '')), (None, []))

    def test_jsonl_skips_blank_lines(self):
        path = self.write('b.jsonl', '{"a": "1"}\n\n{"a": "2"}\n')
        self.assertEqual(self.read(path), (['a'], [['1'], ['2']]))

    def test_missing_keys_are_blank(self):
        path = self.write('m.jsonl', '{"a": "1", "b": "x"}\n{"a": "2"}\n')
        self.assertEqual(self.read(path), (['a', 'b'], [['1', 'x'], ['2', '']]))


class BadInputTest(TablesTestCase):
    def assert_table_error(self, name, text):
        path = self.write(name, text)
        with self.assertRaises(TableError):
            self.read(path)

    def test_bad_json(self):
        self.assert_table_error('bad.json', '[{"a": 1},')
        self.assert_table_error('obj.json', '{"a": 1}')
        self.assert_table_error('scalars.json', '[1, 2]')

    def test_bad_jsonl(self):
        self.assert_table_error('bad.jsonl', '{"a": 1}\nnot json\n')
        self.assert_table_error('list.jsonl', '[1]\n')

    def test_extra_columns_after_the_first_record(self):
        self.assert_table_error('extra.jsonl', '{"a": 1}\n{"a": 2, "user": "x"}\n')
        self.assert_table_error('notobj.jsonl', '{"a": 1}\n[2]\n')

    def test_record_rows_of_nothing(self):
        header, rows = record_rows([], 'x')
        self.assertIsNone(header)
        self.assertEqual(list(rows), [])


if __name__ == '__main__':
    unittest.main()
