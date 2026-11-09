"""Fixed synthetic plans and denial checks; no actual Guosen response fixtures."""
from dataclasses import replace
import hashlib
import importlib.util
from pathlib import Path
import sys
import unittest

from fixture_plan import inspect_fixture_plan, Refused

SOURCE = Path(__file__).resolve().parents[2] / 'managed-long-20261109/account-isolation/readonly_isolation.py'
SOURCE_SHA = '3b59823e330b2c9cd833accc4ba8365524a4733dae832854e886c1cc3df69e5a'
if hashlib.sha256(SOURCE.read_bytes()).hexdigest() != SOURCE_SHA:
    raise RuntimeError('REUSED_FAKE_DISPATCHER_SOURCE_CHANGED')
spec = importlib.util.spec_from_file_location('_iquant_reused_project_fake_only', SOURCE)
fake = importlib.util.module_from_spec(spec)
sys.modules[spec.name] = fake
spec.loader.exec_module(fake)

AUDIT = []


def request():
    return {'fields': ['open', 'high', 'low', 'close', 'volume', 'amount'],
            'stock_code': ['600000.SH', '000001.SZ'],
            'start_time': '20200102', 'end_time': '20200103',
            'skip_paused': False, 'period': '1d', 'dividend_type': 'none', 'count': -1}


class RequestPlans(unittest.TestCase):
    def inspect(self, body=None):
        return inspect_fixture_plan(request() if body is None else body, enabled=True, synthetic=True)

    def test_default_closed_before_any_vendor_object_or_callback(self):
        for options in ({}, {'enabled': True}, {'synthetic': True},
                        {'enabled': 1, 'synthetic': True}, {'enabled': True, 'synthetic': 1}):
            with self.subTest(options=options), self.assertRaises(Refused):
                inspect_fixture_plan(request(), **options)

    def test_documented_contextinfo_plan_never_claims_units_or_publication(self):
        value = self.inspect()
        self.assertEqual(value['request_plan']['method'], 'ContextInfo.get_market_data')
        self.assertEqual(value['request_plan']['kwargs'], request())
        self.assertTrue(all(v is None for v in value['unknowns'].values()))
        self.assertNotIn('AUTHORITATIVE_SIMULATION_NAMESPACE_UNVERIFIED', value['blocking_gates'])
        self.assertIn('DATA_LICENSE_AND_USE_UNVERIFIED', value['blocking_gates'])
        self.assertIn('CURRENT_CLIENT_API_COMPATIBILITY_UNVERIFIED', value['blocking_gates'])
        self.assertFalse(value['market_requires_broker_simulation_identity'])
        self.assertFalse(value['local_paper_requires_broker_execution_account'])
        self.assertIsNone(value['account_unknowns']['simulation_namespace'])
        self.assertIn('AUTHORITATIVE_SIMULATION_NAMESPACE_UNVERIFIED', value['account_query_blocking_gates'])
        self.assertIn('ACCOUNT_READ_PERMISSION_UNVERIFIED', value['account_query_blocking_gates'])
        self.assertIn('SIMULATION_ORDER_ADAPTER_NOT_IMPLEMENTED', value['simulation_order_blocking_gates'])
        self.assertIn('SIMULATION_ORDER_PERMISSION_UNVERIFIED', value['simulation_order_blocking_gates'])
        self.assertFalse(value['provider_connected'])
        self.assertFalse(value['provider_authorized'])
        self.assertEqual(value['publishable_rows'], [])
        self.assertEqual(value['effective_day_increment'], 0)
        self.assertEqual(value['real_shadow_start'], 'BLOCKED')
        self.assertFalse(value['live_enabled'])

    def test_no_default_fill_adjustment_current_bar_or_xtdata_argument_translation(self):
        for key, bad in [('skip_paused', True), ('skip_paused', None), ('dividend_type', 'front'),
                         ('dividend_type', 'back'), ('period', 'tick'), ('count', 1), ('count', True)]:
            body = request(); body[key] = bad
            with self.subTest(key=key, bad=bad), self.assertRaises(Refused):
                self.inspect(body)
        for extra in ('field_list', 'stock_list', 'fill_data', 'received_at', 'available_at',
                      'volume_unit', 'provider_verified', 'calendar_complete', 'timestamp_timezone',
                      'corporate_actions_verified', 'account', 'endpoint', 'load_fixture'):
            body = request(); body[extra] = 'untrusted'
            with self.subTest(extra=extra), self.assertRaises(Refused):
                self.inspect(body)

    def test_dates_are_calendar_dates_never_backdated_receipt_or_missing_calendar_fill(self):
        for start, end in [('20200230', '20200301'), ('2020-01-02', '20200103'),
                           ('20200102000000', '20200103'), ('20200104', '20200103'),
                           ('20200102', '20200302'), (1577923200000, '20200103')]:
            body = request(); body.update(start_time=start, end_time=end)
            with self.subTest(start=start, end=end), self.assertRaises(Refused):
                self.inspect(body)
        self.assertIsNone(self.inspect()['unknowns']['provider_available_at'])

    def test_no_implicit_symbol_index_foreign_market_or_duplicate_symbols_in_plan(self):
        for symbols in ([], ['600000.SH', '600000.SH'], ['600000'], ['SH.600000'],
                        ['000300.SH'], ['00700.HK'], None):
            body = request(); body['stock_code'] = symbols
            with self.subTest(symbols=symbols), self.assertRaises(Refused):
                self.inspect(body)
        for fields in ([], ['close'], ['open'] * 6, ['open', 'high', 'low', 'close', 'volume', 'stockStatus']):
            body = request(); body['fields'] = fields
            with self.subTest(fields=fields), self.assertRaises(Refused):
                self.inspect(body)

    def test_descriptor_output_is_detached_and_never_becomes_authorization(self):
        body = request(); value = self.inspect(body)
        body['stock_code'].append('000002.SZ')
        self.assertEqual(len(value['request_plan']['kwargs']['stock_code']), 2)
        value['request_plan']['kwargs']['fields'].clear()
        value['blocking_gates'].clear()
        again = self.inspect()
        self.assertEqual(len(again['request_plan']['kwargs']['fields']), 6)
        self.assertTrue(again['blocking_gates'])
        self.assertFalse(again['provider_authorized'])


    def test_custom_equalities_and_non_exact_string_keys_never_execute(self):
        calls = []
        class EqualAnything:
            def __init__(self, name): self.name = name
            def __eq__(self, other):
                calls.append((self.name, other))
                return True
            def __hash__(self): return hash(self.name)
        class StringSubclass(str):
            def __eq__(self, other):
                calls.append(('str-subclass', other))
                return True
            __hash__ = str.__hash__
        for field in ('period', 'dividend_type'):
            for value in (EqualAnything(field), StringSubclass('1d' if field == 'period' else 'none')):
                body = request(); body[field] = value
                calls.clear()
                with self.subTest(field=field, kind=type(value).__name__), self.assertRaises(Refused):
                    self.inspect(body)
                self.assertEqual(calls, [])
        for key in (EqualAnything('count'), StringSubclass('count')):
            body = request(); count = body.pop('count'); body[key] = count
            self.assertEqual(len(body), 8)
            calls.clear()
            with self.subTest(key_kind=type(key).__name__), self.assertRaises(Refused):
                self.inspect(body)
            self.assertEqual(calls, [])


class AccountDenials(unittest.TestCase):
    def setUp(self):
        self.sdk = fake.ReadFakeSDK()
        self.clock = fake.FixtureClock()
        self.dispatch = fake.ReadOnlyDispatcher(self.sdk, enabled=True, clock=self.clock)
        self.grant = self.dispatch.authorize(identity=fake.APPROVED_FIXTURE, confirmed=True)

    def tearDown(self):
        self.assertEqual(self.sdk.calls, [])
        self.assertEqual(self.sdk.cancel_calls, [])
        AUDIT.append({'test': self.id(), 'fake_reads': len(self.sdk.read_calls),
                      'order_calls': len(self.sdk.calls), 'cancel_calls': len(self.sdk.cancel_calls)})

    def read(self, method='get_cash', **options):
        return self.dispatch.read(method, account='fixture-stock-1',
                                  grant=options.get('grant', self.grant))

    def test_only_project_fake_read_names_dispatch_and_vendor_function_names_are_not_aliased(self):
        for _ in range(2):
            self.assertEqual(self.read()['fixture_cash'], '1000.00')
            self.assertEqual(self.read('get_positions')['fixture_positions'], [])
        before = list(self.sdk.read_calls)
        for name in ('get_trade_detail_data', 'ContextInfo.get_market_data', 'get_market_data_ex',
                     'get_trading_dates', 'ContextInfo.get_divid_factors',
                     'set_account', 'passorder', 'order_shares', 'order_value', 'cancel', 'do_order'):
            with self.subTest(name=name), self.assertRaises(fake.Blocked):
                self.read(name)
        self.assertEqual(self.sdk.read_calls, before)

    def test_same_account_string_with_sim_live_or_stock_category_is_not_identity_proof(self):
        self.assertEqual(fake.REAL_ACCOUNT_TYPE_ALLOWLIST, ())
        for environment, kind in (('SIM', 'stock'), ('REAL', 'stock'), ('FAKE_ONLY', 'stock'),
                                   ('FAKE_ONLY', 'STOCK'), ('FAKE_ONLY', 'credit'),
                                   ('SIMULATION', 'SYNTHETIC_STOCK')):
            identity = fake.FixtureIdentity('fixture-stock-1', environment, kind)
            self.sdk.switch_identity(identity)
            with self.subTest(environment=environment, kind=kind), self.assertRaises(fake.Blocked):
                self.dispatch.authorize(identity=identity, confirmed=True)
            with self.assertRaises(fake.Blocked):
                self.read()
        self.assertEqual(self.sdk.read_calls, [])

    def test_registration_logged_in_and_unverified_status_cannot_admit_real_like_sdk(self):
        class UnverifiedVendorObject:
            def __getattribute__(self, name):
                raise AssertionError('UNVERIFIED_VENDOR_OBJECT_MUST_NOT_BE_ACCESSED')
        denied = fake.ReadOnlyDispatcher(UnverifiedVendorObject(), enabled=True)
        with self.assertRaises(fake.Blocked):
            denied.authorize(identity=fake.APPROVED_FIXTURE, confirmed=True)
        for status in ({'registered': True}, {'logged_in': True, 'account_type': 'SIM'},
                       {'m_strStatus': 'SIM'}, {'permission': 'stock', 'namespace': 'simulation'}):
            self.sdk.reported_status = status
            self.sdk.switch_identity(fake.FixtureIdentity('unverified-vendor-account'))
            with self.subTest(status=status), self.assertRaises(fake.Blocked):
                self.dispatch.authorize(identity=self.sdk.identity, confirmed=True)
        self.assertEqual(self.sdk.read_calls, [])

    def test_grants_cannot_cross_dispatcher_generation_or_expiry_boundary(self):
        other = fake.ReadOnlyDispatcher(self.sdk, enabled=True, clock=self.clock)
        with self.assertRaises(fake.Blocked):
            other.read('get_cash', account='fixture-stock-1', grant=self.grant)
        with self.assertRaises(fake.Blocked):
            self.read(grant=replace(self.grant, expires_at=1000))
        self.sdk.switch_identity(fake.FixtureIdentity('other-account'))
        self.sdk.switch_identity(fake.APPROVED_FIXTURE)
        with self.assertRaises(fake.Blocked):
            self.read()
        self.grant = self.dispatch.authorize(identity=fake.APPROVED_FIXTURE, confirmed=True)
        self.clock.now = self.grant.expires_at
        with self.assertRaises(fake.Blocked):
            self.read()

    def test_instance_method_override_and_vendor_like_cash_response_do_not_forward_capability(self):
        self.sdk.cash_for = self.sdk.order_volume
        self.assertTrue(self.read()['synthetic'])
        for response in ({'account_id': 'fixture-stock-1', 'm_dAvailable': '1000.00'},
                         {'account_id': 'another-account', 'synthetic': True, 'fixture_cash': '1000.00'},
                         {'account_id': 'fixture-stock-1', 'synthetic': False, 'fixture_cash': '1000.00'}):
            self.sdk.forge_result = response
            with self.subTest(response=response), self.assertRaises(fake.Blocked):
                self.read()

    def test_identity_switch_while_fake_read_in_progress_discards_response(self):
        original = fake.ReadFakeSDK.positions_for
        def switched(sdk, account):
            response = original(sdk, account)
            sdk.switch_identity(fake.FixtureIdentity(account, 'UNVERIFIED_SIM_NAMESPACE'))
            return response
        fake.ReadFakeSDK.positions_for = switched
        try:
            with self.assertRaises(fake.Blocked):
                self.read('get_positions')
        finally:
            fake.ReadFakeSDK.positions_for = original
