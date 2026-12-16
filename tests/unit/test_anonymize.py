"""sjexport.anonymize: column rules, host lists, IDs and the mapping file."""
import json
import os
import re
import stat
import tempfile
import unittest

from sjexport import anonymize as an


def lookup_from(mapping):
    """A lookup that numbers names in order of first use, like the real map."""
    def lookup(name):
        if name not in mapping:
            mapping[name] = f"node_{len(mapping) + 1:04d}"
        return mapping[name]
    return lookup


class ClassifyTest(unittest.TestCase):
    def test_kinds(self):
        header = ['User', ' group ', 'account', 'job_id', 'job_name', 'nodelist', 'comment']
        kinds = [(name, kind, category) for _i, name, kind, category in an.classify(header)]
        self.assertEqual(kinds, [
            ('User', 'id', 'user'), (' group ', 'id', 'group'), ('account', 'id', 'account'),
            ('job_id', 'safe', None), ('job_name', 'jobname', None),
            ('nodelist', 'id', 'node'), ('comment', 'unreviewed', None),
        ])

    def test_every_id_category_has_a_prefix(self):
        for category in set(an.ID_COLUMNS.values()) | {'project'}:
            self.assertIn(category, an.PREFIXES)

    def test_no_column_is_both_safe_and_an_id(self):
        self.assertEqual(an.SAFE_COLUMNS & set(an.ID_COLUMNS), set())
        self.assertEqual(an.SAFE_COLUMNS & an.JOB_NAME_COLUMNS, set())

    def test_cell_tolerates_short_rows(self):
        self.assertEqual(an.cell(['a'], 0), 'a')
        self.assertEqual(an.cell(['a'], 3), '')


class HostListTest(unittest.TestCase):
    def test_split_top_level_ignores_commas_in_brackets(self):
        self.assertEqual(an.split_top_level('n[1-2,5],gpu01+gpu02'),
                         (['n[1-2,5]', 'gpu01', 'gpu02'], [',', '+']))
        self.assertEqual(an.split_top_level(''), ([''], []))

    def test_expand_ranges_keep_zero_padding(self):
        self.assertEqual(an.expand_host('node[001-003,007]'),
                         ['node001', 'node002', 'node003', 'node007'])
        self.assertEqual(an.expand_host('n[8-10]'), ['n8', 'n9', 'n10'])

    def test_expand_several_groups(self):
        self.assertEqual(an.expand_host('r[1-2]-n[01-02]'),
                         ['r1-n01', 'r1-n02', 'r2-n01', 'r2-n02'])

    def test_plain_host_is_itself(self):
        self.assertEqual(an.expand_host('login1'), ['login1'])

    def test_unparseable_or_huge_expressions_are_none(self):
        for expr in ('n[a-b]', 'n[5-1]', 'n[1-2', 'n]1[', 'n[[1]]', 'n[0-100000]',
                     'a[0-999]b[0-999]'):
            self.assertIsNone(an.expand_host(expr), expr)

    def test_token_prefixes_and_suffixes_are_kept(self):
        m = {}
        lookup = lookup_from(m)
        self.assertEqual(an.rewrite_host_token('node7/0*4', lookup), 'node_0001/0*4')    # PBS
        self.assertEqual(an.rewrite_host_token('slot1@node7', lookup), 'slot1@node_0001')  # HTCondor
        self.assertEqual(an.rewrite_host_token('16*node7', lookup), '16*node_0001')      # LSF
        self.assertEqual(an.rewrite_host_token('node8:9618', lookup), 'node_0002:9618')
        self.assertEqual(an.rewrite_host_token('  ', lookup), '')

    def test_a_host_in_a_range_gets_the_id_it_gets_alone(self):
        m = {}
        lookup = lookup_from(m)
        alone = an.rewrite_hosts('node002', lookup)
        listed = an.rewrite_hosts('node[001-002]', lookup)
        self.assertEqual(listed.split(',')[1], alone)

    def test_separators_are_kept(self):
        m = {}
        out = an.rewrite_hosts('a/0+b/1,c', lookup_from(m))
        self.assertEqual(out, 'node_0001/0+node_0002/1,node_0003')

    def test_placeholders_pass_through(self):
        for value in ('None assigned', 'None', '(null)', 'N/A', 'Unknown'):
            self.assertEqual(an.rewrite_hosts(value, lookup_from({})), value)

    def test_an_unparseable_expression_is_mapped_whole(self):
        m = {}
        self.assertEqual(an.rewrite_hosts('n[a-b]', lookup_from(m)), 'node_0001')
        self.assertEqual(list(m), ['n[a-b]'])


class RewriteTest(unittest.TestCase):
    def lookup(self, name):
        return 'X_' + name

    def test_lists_are_mapped_item_by_item(self):
        self.assertEqual(an.rewrite('partition', 'a, b,,c', self.lookup), 'X_a,X_b,X_c')
        self.assertEqual(an.rewrite('qos', 'normal', self.lookup), 'X_normal')

    def test_the_default_partition_mark_is_kept(self):
        self.assertEqual(an.rewrite('partition', 'compute*', self.lookup), 'X_compute*')
        self.assertEqual(an.rewrite('partition', '*', self.lookup), 'X_*')
        # Only partitions carry the mark; other categories map the name as is
        self.assertEqual(an.rewrite('queue', 'q*', self.lookup), 'X_q*')

    def test_empty_cells_stay_empty(self):
        self.assertEqual(an.rewrite('user', '', self.lookup), '')

    def test_accounts_are_one_name(self):
        self.assertEqual(an.rewrite('account', 'a,b', self.lookup), 'X_a,b')


class AssignIdsTest(unittest.TestCase):
    def test_sorted_and_continuing(self):
        m = {'zed': 'user_0003'}
        self.assertEqual(an.assign_ids(m, 'user', ['bob', 'zed', 'amy']), 2)
        self.assertEqual(m, {'zed': 'user_0003', 'amy': 'user_0004', 'bob': 'user_0005'})

    def test_independent_of_input_order(self):
        a, b = {}, {}
        an.assign_ids(a, 'group', ['g3', 'g1', 'g2'])
        an.assign_ids(b, 'group', ['g2', 'g3', 'g1'])
        self.assertEqual(a, b)

    def test_ids_never_wrap_or_collide(self):
        m = {}
        an.assign_ids(m, 'group', [f"g{i}" for i in range(2000)])
        self.assertEqual(len(set(m.values())), 2000)
        self.assertTrue(all(re.match(r'^group_\d{4,}$', v) for v in m.values()))

    def test_shuffle_uses_the_same_ids(self):
        m = {}
        an.assign_ids(m, 'project', ['p1', 'p2', 'p3'], shuffle=True)
        self.assertEqual(sorted(m.values()), ['project_0001', 'project_0002', 'project_0003'])


class JobNameHashTest(unittest.TestCase):
    KEY = '00' * 32

    def test_stable_and_per_user(self):
        h = an.hash_job_name(self.KEY, 'u1', 'train')
        self.assertEqual(h, an.hash_job_name(self.KEY, 'u1', 'train'))
        self.assertNotEqual(h, an.hash_job_name(self.KEY, 'u2', 'train'))
        self.assertNotEqual(h, an.hash_job_name('11' * 32, 'u1', 'train'))
        self.assertRegex(h, r'^job_[0-9a-f]{16}$')

    def test_user_and_name_can_not_be_shifted(self):
        self.assertNotEqual(an.hash_job_name(self.KEY, 'ab', 'c'),
                            an.hash_job_name(self.KEY, 'a', 'bc'))


class MappingFileTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.path = os.path.join(self.tmp.name, 'map.json')

    def tearDown(self):
        self.tmp.cleanup()

    def write(self, data):
        with open(self.path, 'w') as fh:
            fh.write(data if isinstance(data, str) else json.dumps(data))

    def test_missing_or_empty_file_gives_a_new_mapping(self):
        self.assertEqual(an.load_mapping(self.path)['maps'], {})
        self.write('')
        m = an.load_mapping(self.path)
        self.assertRegex(m['hmac_key'], r'^[0-9a-f]{64}$')

    def test_round_trip_is_private(self):
        data = an.new_mapping()
        data['maps']['user'] = {'alice': 'user_0001'}
        an.write_mapping(self.path, data)
        self.assertEqual(stat.S_IMODE(os.stat(self.path).st_mode), 0o600)
        self.assertEqual(an.load_mapping(self.path), data)
        self.assertEqual(os.listdir(self.tmp.name), ['map.json'])

    def test_old_text_mappings_are_refused(self):
        self.write('alice -> user_0001\n')
        with self.assertRaises(an.AnonymizerError):
            an.load_mapping(self.path)

    def test_other_versions_are_refused(self):
        data = an.new_mapping()
        data['version'] = 99
        self.write(data)
        with self.assertRaisesRegex(an.AnonymizerError, 'unsupported version'):
            an.load_mapping(self.path)

    def test_damaged_files_are_refused(self):
        for damage in ({'maps': []}, {'maps': {'user': {'a': 1}}}, {'hmac_key': 'short'}):
            data = an.new_mapping()
            data.update(damage)
            self.write(data)
            with self.assertRaisesRegex(an.AnonymizerError, 'damaged'):
                an.load_mapping(self.path)


class ProjectPatternTest(unittest.TestCase):
    def setUp(self):
        self.saved = os.environ.pop(an.PROJECT_PATTERN_ENV, None)

    def tearDown(self):
        os.environ.pop(an.PROJECT_PATTERN_ENV, None)
        if self.saved is not None:
            os.environ[an.PROJECT_PATTERN_ENV] = self.saved

    def test_unset_means_no_project_column(self):
        self.assertIsNone(an.project_pattern())

    def test_needs_exactly_one_group(self):
        os.environ[an.PROJECT_PATTERN_ENV] = r'proj\d+'
        with self.assertRaisesRegex(an.AnonymizerError, 'exactly one capture group'):
            an.project_pattern()

    def test_invalid_pattern_message_does_not_echo_it(self):
        os.environ[an.PROJECT_PATTERN_ENV] = 'secretsite([0-9]+'
        with self.assertRaises(an.AnonymizerError) as ctx:
            an.project_pattern()
        self.assertNotIn('secretsite', str(ctx.exception))

    def test_project_number(self):
        os.environ[an.PROJECT_PATTERN_ENV] = r'proj([0-9]+)'
        pattern = an.project_pattern()
        self.assertEqual(an.project_number(pattern, 'proj123_general'), '123')
        self.assertIsNone(an.project_number(pattern, 'lab_general'))
        self.assertIsNone(an.project_number(re.compile(r'proj([0-9]*)'), 'proj_x'))

    def test_project_account_index(self):
        self.assertEqual(an.project_account_index(['user', 'Account']), 1)
        with self.assertRaisesRegex(an.AnonymizerError, "already has a 'project' column"):
            an.project_account_index(['account', 'project'])
        with self.assertRaisesRegex(an.AnonymizerError, "needs an 'account' column"):
            an.project_account_index(['user'])


if __name__ == '__main__':
    unittest.main()
