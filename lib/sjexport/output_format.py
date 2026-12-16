"""Convert an export's CSV to JSON or JSON Lines: output_format <in.csv> <out.json|out.jsonl>

The exporters write CSV; with --format they convert it as the last step. Prints
the number of records written.
"""

import sys

from sjexport.tables import open_table, table_writer


def convert(input_path, output_path):
    """Copy a table into the format output_path's name gives; return the number of rows."""
    count = 0
    with open_table(input_path) as (header, rows):
        with table_writer(output_path, header or []) as write:
            for row in rows:
                write(row)
                count += 1
    return count


if __name__ == '__main__':
    print(convert(sys.argv[1], sys.argv[2]))
