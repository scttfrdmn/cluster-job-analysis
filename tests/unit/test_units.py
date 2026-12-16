"""sjexport.units: qacct memory values."""
import unittest

from sjexport.units import qacct_mem_mb


class QacctMemMbTest(unittest.TestCase):
    def test_suffixes_are_1024_based(self):
        self.assertEqual(qacct_mem_mb('1.000G'), '1024')
        self.assertEqual(qacct_mem_mb('512.000M'), '512')
        self.assertEqual(qacct_mem_mb('1.000T'), str(1024 * 1024))
        self.assertEqual(qacct_mem_mb('2048.000K'), '2')

    def test_son_of_grid_engine_b_suffix(self):
        self.assertEqual(qacct_mem_mb('2.479GB'), qacct_mem_mb('2.479G'))
        self.assertEqual(qacct_mem_mb('2.479gb'), qacct_mem_mb('2.479G'))

    def test_plain_number_is_unit_bytes(self):
        self.assertEqual(qacct_mem_mb('55834214400'), '53247')
        # ru_maxrss is getrusage's KB
        self.assertEqual(qacct_mem_mb('1048576', 1024), '1024')

    def test_rounds_down_to_whole_mb(self):
        self.assertEqual(qacct_mem_mb('1.999M'), '1')
        self.assertEqual(qacct_mem_mb('1023'), '0')

    def test_zero_and_unreadable_values_are_blank(self):
        for value in ('0', '0.000', '0.000G', '', None, '-', 'NONE', '1.0X', '1,024M', '-1G'):
            self.assertEqual(qacct_mem_mb(value), '', value)

    def test_surrounding_whitespace_is_ignored(self):
        self.assertEqual(qacct_mem_mb('  1.000G \n'), '1024')


if __name__ == '__main__':
    unittest.main()
