"""Synthetic encodings only; syntactic validity does not establish a listing."""
import copy
import importlib.util
from pathlib import Path
import unittest

ROOT = Path(__file__).resolve().parents[1]


def load(name, path):
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec); spec.loader.exec_module(module)
    return module


encoding = load('encoding_under_test', ROOT/'apps/api/symbol_encoding.py')


def compact(value):
    return encoding.convert_symbol(value, source_format='DOTTED_V1', target_format='COMPACT_V1')


def dotted(value):
    return encoding.convert_symbol(value, source_format='COMPACT_V1', target_format='DOTTED_V1')


class EncodingTests(unittest.TestCase):
    def test_every_supported_prefix_and_suffix_is_bijective(self):
        # Exhaust the 8,000 permitted syntax combinations, not real listed issuers.
        seen = set()
        for exchange, prefixes in [('SH', ('600','601','603','605')), ('SZ', ('000','001','002','003'))]:
            for prefix in prefixes:
                for suffix in range(1000):
                    original = f'{exchange}.{prefix}{suffix:03d}'
                    result = compact(original)
                    self.assertEqual(result, original.replace('.', ''))
                    self.assertEqual(dotted(result), original)
                    self.assertNotIn(result, seen)
                    seen.add(result)
        self.assertEqual(len(seen), 8000)

    def test_leading_zero_and_order_preserved(self):
        source = ['SZ.000001','SH.600000','SZ.003000']
        result = encoding.convert_universe(source, source_format='DOTTED_V1', target_format='COMPACT_V1')
        self.assertEqual(result, ['SZ000001','SH600000','SZ003000'])
        self.assertEqual(encoding.convert_universe(result, source_format='COMPACT_V1', target_format='DOTTED_V1'), source)
        self.assertIsNot(result, source)

    def test_explicit_format_required_even_for_already_formatted_input(self):
        for value, source in [('SH600000','DOTTED_V1'),('SH.600000','COMPACT_V1')]:
            with self.assertRaisesRegex(ValueError, 'SYMBOL_FORMAT_OR_SCOPE_MISMATCH'):
                encoding.convert_symbol(value, source_format=source, target_format=source)
        self.assertEqual(encoding.convert_symbol('SZ.000001', source_format='DOTTED_V1', target_format='DOTTED_V1'), 'SZ.000001')

    def test_ambiguous_aliases_and_unicode_refused(self):
        for value in ['600000','000001','600000.SH','sh.600000','SH 600000',' SH.600000',
                      'SH.600000 ','SH.600000\n','ＳＨ.600000','SH.600０００','SH.600٠٠٠',
                      'SH。600000','SH..600000','SH.60000','SH.6000000','SH.600000\x00',
                      'ins_SH_600000','SH.600000/SZ.000001']:
            with self.subTest(value=value), self.assertRaises(ValueError): compact(value)

    def test_exchange_and_existing_board_scope_cannot_be_inferred_or_expanded(self):
        for value in ['SZ.600000','SH.000001','BJ.430001','SH.688001','SZ.300001',
                      'SH.510300','HK.00700','SH.602000','SZ.004000']:
            with self.subTest(value=value), self.assertRaises(ValueError): compact(value)

    def test_numeric_and_unknown_formats_rejected(self):
        for value in (600000, True, None, b'SH.600000', [], {}):
            with self.assertRaises(ValueError): compact(value)
        for value in ('AUTO','dotted','',None,[],True):
            for key in ('source_format','target_format'):
                args = {'source_format':'DOTTED_V1','target_format':'COMPACT_V1',key:value}
                with self.assertRaisesRegex(ValueError,'UNKNOWN_SYMBOL_FORMAT'):
                    encoding.convert_symbol('SH.600000', **args)

    def test_duplicate_and_mixed_alias_universes_reject_without_mutation(self):
        for source in [['SH.600000','SH.600000'],['SH.600000','SH600000'],['SZ.000001','SH.000001']]:
            before = copy.deepcopy(source)
            with self.assertRaises(ValueError):
                encoding.convert_universe(source, source_format='DOTTED_V1', target_format='COMPACT_V1')
            self.assertEqual(source, before)

    def test_universe_shape_and_capacity(self):
        for source in ([], (), 'SH.600000', None, ['SH.600000']*1001):
            with self.assertRaisesRegex(ValueError,'SYMBOL_UNIVERSE_INVALID'):
                encoding.convert_universe(source, source_format='DOTTED_V1', target_format='COMPACT_V1')

    def test_explicit_preflight_handoff_preserves_existing_safety_boundary(self):
        helper = load('preflight_fixture', ROOT/'tests/test_shadow_readiness.py')
        original = helper.fixture()
        incoming = copy.deepcopy(original)
        incoming['protocol']['symbols'] = [dotted(s) for s in original['protocol']['symbols']]
        for row in incoming['observation']['rows']: row['symbol'] = dotted(row['symbol'])
        before = copy.deepcopy(incoming)
        self.assertFalse(helper.module.assess_readiness(incoming, checked_at=helper.NOW)['contract_checks_passed'])
        adapted = copy.deepcopy(incoming)
        adapted['protocol']['symbols'] = encoding.convert_universe(incoming['protocol']['symbols'],
            source_format='DOTTED_V1', target_format='COMPACT_V1')
        for row in adapted['observation']['rows']: row['symbol'] = compact(row['symbol'])
        result = helper.module.assess_readiness(adapted, checked_at=helper.NOW)
        self.assertTrue(result['contract_checks_passed'], result)
        self.assertEqual(adapted, original)
        self.assertEqual(incoming, before)
        self.assertEqual(result['real_shadow_start'], 'BLOCKED')
        self.assertEqual(result['effective_day_increment'], 0)
        self.assertFalse(result['live_permission'])

    def test_action_selection_receives_same_explicit_identity_without_mutating_raw(self):
        helper = load('action_fixture', ROOT/'tests/test_shadow_action_readiness.py')
        original = helper.fixture(); b = copy.deepcopy(original)
        raw_symbol = 'SH.600000'
        b['symbols'] = encoding.convert_universe([raw_symbol], source_format='DOTTED_V1', target_format='COMPACT_V1')
        b['versions'][0]['symbol'] = compact(raw_symbol)
        self.assertEqual(b, original)
        result = helper.module.select_action_versions(b, decision_at='2026-11-05T16:00:00+08:00')
        self.assertTrue(result['contract_checks_passed'])
        self.assertEqual(dotted(result['selected_versions'][0]['symbol']), raw_symbol)
        self.assertEqual(result['effective_day_increment'], 0)


if __name__ == '__main__': unittest.main()
