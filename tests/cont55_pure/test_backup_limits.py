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


if __name__ == '__main__':
    unittest.main()
