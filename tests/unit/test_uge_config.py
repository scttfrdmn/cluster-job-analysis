"""sjexport.uge_config: qhost host lists, text and XML."""
import os
import unittest
import xml.etree.ElementTree as ET  # nosec B405 - parses test strings written here

from sjexport.uge_config import (
    FIELDNAMES,
    blank_if_dash,
    parse_qhost_text,
    parse_qhost_xml,
    whole_number,
)

FIXTURES = os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', 'fixtures', 'uge')

NEW_HEADER = ('HOSTNAME                ARCH         NCPU NSOC NCOR NTHR NLOAD  MEMTOT  MEMUSE  SWAPTO  SWAPUS\n'
              '----------------------------------------------------------------------------------------------\n'
              'global                  -               -    -    -    -      -       -       -       -       -\n')
OLD_HEADER = ('HOSTNAME                ARCH         NCPU  LOAD  MEMTOT  MEMUSE  SWAPTO  SWAPUS\n'
              '-------------------------------------------------------------------------------\n'
              'global                  -               -     -       -       -       -       -\n')


class HelpersTest(unittest.TestCase):
    def test_blank_if_dash(self):
        self.assertEqual(blank_if_dash(' - '), '')
        self.assertEqual(blank_if_dash(None), '')
        self.assertEqual(blank_if_dash('lx-amd64'), 'lx-amd64')

    def test_whole_number(self):
        self.assertEqual(whole_number('16.000000'), '16')
        self.assertEqual(whole_number('16'), '16')
        for value in ('', None, 'x', '-1'):
            self.assertEqual(whole_number(value), '', value)


class TextTest(unittest.TestCase):
    def test_columns_are_read_by_header_name(self):
        hosts = parse_qhost_text((NEW_HEADER + 'n1  lx-amd64  32  2  16  2  14.23  256.0G  198.4G  64.0G  2.1G\n')
                                 .splitlines(True))
        self.assertEqual(hosts, [{'hostname': 'n1', 'num_proc': '32', 'mem_total_mb': '262144',
                                  'slots_total': '', 'arch': 'lx-amd64', 'load_avg': '14.23'}])

    def test_older_layout_without_socket_columns(self):
        hosts = parse_qhost_text((OLD_HEADER + 'n1  lx24-amd64  8  0.50  15.7G  1.0G  2.0G  0.0\n')
                                 .splitlines(True))
        self.assertEqual(hosts[0]['num_proc'], '8')
        self.assertEqual(hosts[0]['load_avg'], '0.50')
        self.assertEqual(hosts[0]['mem_total_mb'], str(int(15.7 * 1024)))

    def test_dashes_and_zero_memory_are_blank(self):
        hosts = parse_qhost_text((NEW_HEADER + 'n2  lx-amd64  40  2  20  2  -  0G  0G  64.0G  0G\n')
                                 .splitlines(True))
        self.assertEqual((hosts[0]['load_avg'], hosts[0]['mem_total_mb']), ('', ''))

    def test_qhost_f_resource_lines_are_not_hosts(self):
        text = NEW_HEADER + ('n1  lx-amd64  32  2  16  2  1.0  256.0G  1G  0  0\n'
                             '    hl:arch=lx-amd64\n'
                             '    hc:slots=32.000000\n')
        self.assertEqual([h['hostname'] for h in parse_qhost_text(text.splitlines(True))], ['n1'])

    def test_nothing_before_the_header_is_a_host(self):
        self.assertEqual(parse_qhost_text(['error: no header\n', 'n1 lx 32\n']), [])

    def test_fixture(self):
        with open(os.path.join(FIXTURES, 'qhost.txt')) as f:
            hosts = parse_qhost_text(f)
        self.assertEqual(len(hosts), 6)
        bigmem = [h for h in hosts if h['hostname'] == 'bigmem01'][0]
        self.assertEqual((bigmem['num_proc'], bigmem['mem_total_mb'], bigmem['load_avg']),
                         ('64', str(2 * 1024 * 1024), '2.10'))


class XmlTest(unittest.TestCase):
    def test_fixture(self):
        root = ET.parse(os.path.join(FIXTURES, 'qhost_F.xml')).getroot()  # nosec B314 - test fixture
        hosts = parse_qhost_xml(root)
        self.assertEqual([list(h) for h in hosts], [FIELDNAMES, FIELDNAMES])
        self.assertEqual(hosts[0], {'hostname': 'gpu-node01.cluster.example.edu', 'num_proc': '32',
                                    'mem_total_mb': str(int(251.6 * 1024)), 'slots_total': '',
                                    'arch': 'lx-amd64', 'load_avg': '12.03'})

    def test_slots_and_univa_memory_from_resources(self):
        root = ET.fromstring(  # nosec B314 - test string
            "<qhost><host name='n1'>"
            "<hostvalue name='num_proc'>16</hostvalue>"
            "<hostvalue name='mem_total'>-</hostvalue>"
            "<resourcevalue name='slots' dominance='hc'>12.000000</resourcevalue>"
            "<resourcevalue name='m_mem_total' dominance='hl'>64.000G</resourcevalue>"
            "</host><host name='global'/></qhost>")
        hosts = parse_qhost_xml(root)
        self.assertEqual(len(hosts), 1)
        self.assertEqual((hosts[0]['slots_total'], hosts[0]['mem_total_mb']), ('12', '65536'))


if __name__ == '__main__':
    unittest.main()
