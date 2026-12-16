"""sjexport.pbs_config and pbs_config_summary: pbsnodes -a node lists."""
import os
import unittest

from sjexport.pbs_config import FIELDNAMES, node_row, parse_pbsnodes, simplify_state, status_values
from sjexport.pbs_config_summary import summary_lines

FIXTURES = os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', 'fixtures', 'pbs')


def fixture_rows(name):
    with open(os.path.join(FIXTURES, name)) as f:
        return [node_row(attrs) for attrs in parse_pbsnodes(f)]


class ParsePbsnodesTest(unittest.TestCase):
    def test_blocks(self):
        lines = ['n1\n', '     state = free\n', '     np = 4\n', '\n', 'n2\n', '     np = 8\n']
        self.assertEqual(parse_pbsnodes(lines), [{'hostname': 'n1', 'state': 'free', 'np': '4'},
                                                 {'hostname': 'n2', 'np': '8'}])

    def test_value_with_equals_signs(self):
        nodes = parse_pbsnodes(['n1\n', '     status = rectime=1,physmem=10kb\n'])
        self.assertEqual(nodes[0]['status'], 'rectime=1,physmem=10kb')

    def test_attributes_before_a_node_are_ignored(self):
        self.assertEqual(parse_pbsnodes(['     np = 4\n']), [])


class StatusValuesTest(unittest.TestCase):
    def test_torque_status(self):
        values = status_values('opsys=linux,uname=Linux n1 3.10 #1 SMP,physmem=65842412kb,varattr= ,jobs=')
        self.assertEqual((values['physmem'], values['uname'], values['jobs']),
                         ('65842412kb', 'Linux n1 3.10 #1 SMP', ''))
        self.assertEqual(status_values(''), {})


class SimplifyStateTest(unittest.TestCase):
    def test_states(self):
        cases = {'free': 'idle', 'job-exclusive': 'allocated', 'job-busy': 'allocated', 'busy': 'allocated',
                 'down': 'down', 'down,offline': 'down', 'offline': 'down', 'state-unknown': 'state-unknown',
                 'resv-exclusive': 'resv-exclusive', '': ''}
        for state, expected in cases.items():
            self.assertEqual(simplify_state(state), expected, state)


class NodeRowTest(unittest.TestCase):
    def test_every_column(self):
        self.assertEqual(list(node_row({'hostname': 'n'})), FIELDNAMES)

    def test_nothing_reported_stays_blank(self):
        row = node_row({'hostname': 'n'})
        for column in ('cpus', 'memory_mb', 'state', 'state_simplified', 'gpus', 'properties'):
            self.assertEqual(row[column], '', column)
        self.assertEqual(row['node_type'], 'compute')

    def test_schedulable_cpus_win(self):
        self.assertEqual(node_row({'hostname': 'n', 'pcpus': '64', 'resources_available.ncpus': '60'})['cpus'],
                         '60')
        self.assertEqual(node_row({'hostname': 'n', 'np': '16'})['cpus'], '16')
        self.assertEqual(node_row({'hostname': 'n', 'np': 'lots'})['cpus'], '')

    def test_pbs_pro_memory_units(self):
        for value, mb in (('262144mb', '262144'), ('256gb', '262144'), ('263674472kb', '257494'),
                          ('1.5tb', str(int(1.5 * 1024 * 1024))), ('1073741824', '1024')):
            self.assertEqual(node_row({'hostname': 'n', 'resources_available.mem': value})['memory_mb'], mb, value)

    def test_torque_memory_is_physmem_not_totmem(self):
        row = node_row({'hostname': 'n', 'status': 'totmem=81459200kb,physmem=65842412kb'})
        self.assertEqual(row['memory_mb'], '64299')

    def test_gpus(self):
        self.assertEqual(node_row({'hostname': 'n', 'gpus': '4'})['node_type'], 'gpu')
        self.assertEqual(node_row({'hostname': 'n', 'resources_available.ngpus': '0'})['node_type'], 'compute')
        self.assertEqual(node_row({'hostname': 'n', 'gpus': 'x'})['gpus'], '')
        self.assertEqual(node_row({'hostname': 'n', 'properties': 'gpu,v100'})['node_type'], 'gpu')
        self.assertEqual(node_row({'hostname': 'n', 'gpu_status': 'gpu[0]=...'})['node_type'], 'gpu')

    def test_fixtures(self):
        self.assertEqual([(r['hostname'], r['cpus'], r['memory_mb']) for r in fixture_rows('pbsnodes.txt')],
                         [('gpu-node01', '32', '262144'), ('node101', '64', '262144'),
                          ('node102', '64', '262144'), ('bigmem01', '64', '2097152'),
                          ('node103', '40', '196608')])
        torque = fixture_rows('pbsnodes_torque.txt')
        self.assertEqual([(r['cpus'], r['memory_mb'], r['state_simplified']) for r in torque],
                         [('16', '64299', 'idle'), ('32', '257494', 'allocated'), ('16', '', 'down')])


class SummaryTest(unittest.TestCase):
    def test_fixture(self):
        text = '\n'.join(summary_lines(fixture_rows('pbsnodes_torque.txt')))
        self.assertIn('Total Nodes: 3', text)
        self.assertIn('Total CPUs: 64', text)
        self.assertIn('(2 nodes with memory info)', text)
        self.assertIn('Total GPUs: 4', text)

    def test_blank_and_unreadable_values(self):
        text = '\n'.join(summary_lines([{'hostname': 'n', 'cpus': '', 'memory_mb': '', 'gpus': 'x',
                                         'node_type': 'compute', 'state_simplified': ''}]))
        self.assertIn('Total CPUs: 0', text)
        self.assertIn('not reported', text)
        self.assertNotIn('GPU Details', text)

    def test_no_nodes(self):
        self.assertIn('Total Nodes: 0', summary_lines([]))


if __name__ == '__main__':
    unittest.main()
