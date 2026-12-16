"""sjexport.output_format: converting an export's CSV with --format."""
import json
import unittest

from test_tables import HEADER, ROWS, TablesTestCase

from sjexport.output_format import convert


class ConvertTest(TablesTestCase):
    def test_csv_to_each_format(self):
        src = self.write_table('src.csv')
        for ext in ('json', 'jsonl', 'csv'):
            with self.subTest(ext=ext):
                out = self.path('out.' + ext)
                self.assertEqual(convert(src, out), 2)
                self.assertEqual(self.read(out), (HEADER, ROWS))

    def test_header_only_csv(self):
        src = self.write('h.csv', 'job_id,user\n')
        out = self.path('h.json')
        self.assertEqual(convert(src, out), 0)
        with open(out, encoding='utf-8') as fh:
            self.assertEqual(json.load(fh), [])


if __name__ == '__main__':
    unittest.main()
