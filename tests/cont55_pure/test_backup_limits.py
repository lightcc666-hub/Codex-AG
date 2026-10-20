"""Stdlib-only mathematical tests: no application, SQLite, backup or fixtures."""
import importlib.util
from pathlib import Path
import unittest
from unittest.mock import Mock

SPEC = importlib.util.spec_from_file_location('cont55_backup_limits', Path(__file__).resolve().parents[2] / 'apps/api/backup_limits.py')
limits = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(limits)


class BackupLimitPlanningTests(unittest.TestCase):
    def plan(self, assets=None, databases=None, directories=None, **kwargs):
        return limits.plan_backup(assets or {}, databases or {}, directories or [], 'backup_test', '2026-10-20T07:00:00+00:00', **kwargs)

    def test_exact_boundary_and_one_byte_over(self):
        empty = self.plan({'datasets/a': 0}, directories=['datasets'])
        size = limits.LIMIT - empty['manifest_reserved_bytes']
        exact = self.plan({'datasets/a': size}, directories=['datasets'])
        self.assertEqual(exact['reserved_total_bytes'], limits.LIMIT)
        with self.assertRaisesRegex(ValueError, 'BACKUP_LOGICAL_LIMIT'):
            self.plan({'datasets/a': size + 1}, directories=['datasets'])

    def test_database_pages_count_toward_total_before_write(self):
        result = self.plan({'datasets/a': 7}, {'business.sqlite': (4, 4096)}, ['datasets'])
        self.assertEqual(result['payload_bytes'], 16391)
        with self.assertRaisesRegex(ValueError, 'BACKUP_LOGICAL_LIMIT'):
            self.plan(databases={'business.sqlite': (4096, 4096)})

    def test_manifest_and_unicode_paths_are_reserved(self):
        plan = self.plan({'datasets/合成数据': 10}, directories=['datasets'])
        manifest = limits.manifest_value('backup_test', '2026-10-20T07:00:00+00:00', plan['files'], 0.0001)
        manifest['files'][0]['sha256'] = 'f' * 64
        encoded = limits.validate_manifest(plan, manifest)
        self.assertLessEqual(len(encoded), plan['manifest_reserved_bytes'])
        manifest['extra'] = 'x' * (plan['manifest_reserved_bytes'] + 1)
        with self.assertRaisesRegex(ValueError, 'BACKUP_MANIFEST_LIMIT'):
            limits.validate_manifest(plan, manifest)

    def test_parent_traversal_absolute_and_unapproved_inputs_rejected(self):
        for name in ['../outside', '/tmp/source', 'datasets/../secret', 'datasets//file', 'auth_tokens.json', 'backups/old/data', 'datasets/./file', 'datasets\\file']:
            with self.subTest(name=name), self.assertRaises(ValueError):
                self.plan({name: 1}, directories=['datasets'])
        with self.assertRaisesRegex(ValueError, 'BACKUP_PARENT_MISSING'):
            self.plan({'datasets/deep/file': 1}, directories=['datasets'])

    def test_counts_depth_and_noninteger_rejected(self):
        with self.assertRaisesRegex(ValueError, 'BACKUP_ENTRY_LIMIT'):
            self.plan({'datasets/' + str(i): 0 for i in range(limits.MAX_ENTRIES)}, directories=['datasets'])
        for count in [True, -1, 1.5]:
            with self.subTest(count=count), self.assertRaises(ValueError):
                self.plan({'datasets/a': count}, directories=['datasets'])
        for pair in [(True, 4096), (1, 5000), (0, 4096)]:
            with self.subTest(pair=pair), self.assertRaises(ValueError):
                self.plan(databases={'business.sqlite': pair})
        with self.assertRaises(ValueError): limits.relative_path('datasets/' + '/'.join(['a'] * 33))

    def test_once_rejection_is_pure_and_no_backup_is_called(self):
        backup = Mock()
        with self.assertRaisesRegex(ValueError, 'BACKUP_ONCE_ALREADY_CONSUMED'):
            limits.require_unused(True)
            backup()
        backup.assert_not_called()
        limits.require_unused(False)

    def test_order_stable_inputs_unmodified_and_allocation_not_claimed(self):
        assets = {'datasets/z': 3, 'datasets/a': 4}; original = dict(assets)
        first = self.plan(assets, directories=['datasets'])
        second = self.plan(dict(reversed(list(assets.items()))), directories=['datasets'])
        self.assertEqual(first, second); self.assertEqual(assets, original)
        self.assertFalse(limits.manifest_value('backup_test', 'now', first['files'], 1)['allocation_limit_enforced'])

    def test_manifest_fit_does_not_hide_payload_overflow(self):
        plan = self.plan({'datasets/a': 1}, directories=['datasets'])
        manifest = limits.manifest_value('backup_test', 'now', plan['files'], 1)
        plan['limit_bytes'] = plan['payload_bytes']
        with self.assertRaisesRegex(ValueError, 'BACKUP_MANIFEST_LIMIT'):
            limits.validate_manifest(plan, manifest)




class BackupNamespaceMockTests(unittest.TestCase):
    """Execute only two extracted helper functions against fake OS/SQLite objects."""
    def helpers(self, os_fake, sqlite_fake):
        import ast
        import stat
        source = Path(__file__).resolve().parents[2] / 'apps/api/platform.py'
        tree = ast.parse(source.read_text())
        names = {'_backup_database_namespace', '_backup_open_database_pair'}
        selected = ast.Module(body=[node for node in tree.body if isinstance(node, ast.FunctionDef) and node.name in names], type_ignores=[])
        namespace = {'os': os_fake, 'stat': stat, 'sqlite3': sqlite_fake}
        exec(compile(selected, str(source), 'exec'), namespace)
        return namespace

    def regular(self):
        import stat
        from types import SimpleNamespace
        return SimpleNamespace(st_dev=1, st_ino=2, st_mode=stat.S_IFREG | 0o600, st_nlink=1)

    def test_rw_then_lock_then_ro_without_create(self):
        calls = []
        info = self.regular()
        os_fake = Mock()
        def stat_name(name, **kwargs):
            self.assertEqual(kwargs, {'dir_fd': 12, 'follow_symlinks': False})
            if name.endswith(('-wal', '-shm', '-journal')): raise FileNotFoundError(name)
            return info
        os_fake.stat.side_effect = stat_name
        guard = Mock(); source = Mock(); stack = Mock()
        guard.execute.side_effect = lambda sql: calls.append(sql)
        source.execute.side_effect = lambda sql: calls.append(sql)
        sqlite_fake = Mock()
        def connect(database_uri, **kwargs):
            self.assertEqual(kwargs, {'uri': True, 'timeout': 5})
            calls.append(database_uri)
            return guard if database_uri.endswith('mode=rw') else source
        sqlite_fake.connect.side_effect = connect
        namespace = self.helpers(os_fake, sqlite_fake)
        actual = namespace['_backup_open_database_pair'](12, Path('/synthetic/business.sqlite'), stack)
        self.assertIs(actual, source)
        self.assertEqual(calls, ['file:///synthetic/business.sqlite?mode=rw', 'BEGIN IMMEDIATE', 'file:///synthetic/business.sqlite?mode=ro', 'BEGIN'])
        self.assertEqual(stack.callback.call_count, 2)

    def test_symlink_refused_before_sqlite_open(self):
        import stat
        info = self.regular(); info.st_mode = stat.S_IFLNK | 0o777
        os_fake = Mock(); os_fake.stat.return_value = info
        sqlite_fake = Mock()
        namespace = self.helpers(os_fake, sqlite_fake)
        with self.assertRaisesRegex(ValueError, 'BACKUP_NONREGULAR_DATABASE'):
            namespace['_backup_open_database_pair'](12, Path('/synthetic/business.sqlite'), Mock())
        sqlite_fake.connect.assert_not_called()

    def test_changed_identity_refused_before_sql(self):
        os_fake = Mock(); sqlite_fake = Mock(); guard = Mock()
        sqlite_fake.connect.return_value = guard
        namespace = self.helpers(os_fake, sqlite_fake)
        namespace['_backup_database_namespace'] = Mock(side_effect=[{'business.sqlite': (1, 2, 3)}, {'business.sqlite': (1, 9, 3)}])
        with self.assertRaisesRegex(ValueError, 'BACKUP_SOURCE_CHANGED'):
            namespace['_backup_open_database_pair'](12, Path('/synthetic/business.sqlite'), Mock())
        guard.execute.assert_not_called()


if __name__ == '__main__':
    unittest.main()
