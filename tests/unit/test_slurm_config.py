"""sjexport.slurm_config and slurm_config_summary: sinfo -N node lists."""
import os
import unittest

from sjexport.slurm_config import FIELDNAMES, parse_sinfo
from sjexport.slurm_config_summary import base_state, summarize, summary_lines

FIXTURES = os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', 'fixtures', 'slurm')


def fixture_rows():
    with open(os.path.join(FIXTURES, 'sinfo_nodes.txt')) as f:
        return list(parse_sinfo(f))


class ParseSinfoTest(unittest.TestCase):
    def test_gres_with_commas(self):
        rows = list(parse_sinfo(['g1|48|515000|gpu:a100:4(S:0-1),shard:8|gpu|mixed|8/40/0/48\n']))
        self.assertEqual(rows, [dict(zip(FIELDNAMES, ['g1', '48', '515000', 'gpu:a100:4(S:0-1),shard:8',
                                                      'gpu', 'mixed', '8/40/0/48']))])

    def test_blank_and_malformed_lines_are_skipped(self):
        self.assertEqual(list(parse_sinfo(['\n', 'a|b\n', 'sinfo: error: x\n'])), [])

    def test_fixture(self):
        self.assertEqual(len(fixture_rows()), 8)


class BaseStateTest(unittest.TestCase):
    def test_flags_are_removed(self):
        for state, expected in (('idle', 'idle'), ('down*', 'down'), ('mixed+drain', 'mixed'),
                                ('idle~', 'idle'), ('drained@', 'drained'), ('', 'not reported')):
            self.assertEqual(base_state(state), expected, state)


class SummarizeTest(unittest.TestCase):
    def test_nodes_once_and_partitions_per_node(self):
        nodes, partitions = summarize(fixture_rows())
        self.assertEqual(len(nodes), 6)
        self.assertEqual({p: (len(s['nodes']), s['cpus']) for p, s in partitions.items()},
                         {'gpu': (3, 112), 'compute': (3, 192), 'long': (2, 128)})

    def test_report(self):
        text = '\n'.join(summary_lines(fixture_rows()))
        self.assertIn('Total Nodes: 6', text)
        self.assertIn('Total CPUs: 304', text)
        self.assertIn('GPU Nodes: 3', text)
        self.assertIn('down           :    1 nodes', text)

    def test_unreadable_cpus_are_not_counted(self):
        text = '\n'.join(summary_lines([{'NodeName': 'n', 'CPUs': 'N/A', 'Partition': '', 'State': ''}]))
        self.assertIn('Total CPUs: 0', text)
        self.assertIn('not reported', text)


if __name__ == '__main__':
    unittest.main()
