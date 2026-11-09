from dataclasses import replace
import unittest
from readonly_isolation import (APPROVED_FIXTURE, REAL_ACCOUNT_TYPE_ALLOWLIST,
    Blocked, FixtureClock, FixtureIdentity, ReadFakeSDK, ReadOnlyDispatcher)

AUDIT = []


class IsolationTests(unittest.TestCase):
    def setUp(self):
        self.sdk = ReadFakeSDK(reported_status={'account_type': 'SIM', 'logged_in': True})
        self.clock = FixtureClock()
        self.gateway = ReadOnlyDispatcher(self.sdk, enabled=True, clock=self.clock)
        self.grant = self.gateway.authorize(identity=APPROVED_FIXTURE, confirmed=True)

    def tearDown(self):
        # Applies to every positive and negative test, not just rejected orders.
        self.assertEqual(self.sdk.calls, [])
        self.assertEqual(self.sdk.cancel_calls, [])
        AUDIT.append({'test': self.id(), 'order_calls': len(self.sdk.calls),
                      'cancel_calls': len(self.sdk.cancel_calls),
                      'read_calls': len(self.sdk.read_calls)})

    def read(self, method='get_cash', **kwargs):
        args = dict(account='fixture-stock-1', grant=self.grant)
        args.update(kwargs)
        return self.gateway.read(method, **args)

    def test_disabled_by_default(self):
        g = ReadOnlyDispatcher(self.sdk, clock=self.clock)
        with self.assertRaises(Blocked): g.authorize(identity=APPROVED_FIXTURE, confirmed=True)
        with self.assertRaises(Blocked): g.read('get_cash', account='fixture-stock-1', grant=self.grant)
        self.assertEqual(self.sdk.read_calls, [])

    def test_repeated_read_allowed_no_single_use_ticket(self):
        for _ in range(3):
            self.assertEqual(self.read()['fixture_cash'], '1000.00')
            self.assertEqual(self.read('get_positions')['fixture_positions'], [])
        self.assertEqual(len(self.sdk.read_calls), 6)

    def test_all_writes_and_unknown_methods_rejected_before_dispatch(self):
        for method in ['order_volume', 'order_cancel', 'order_cancel_all', 'order_close_all',
                       'order_batch', 'login', 'set_endpoint', 'set_token', '__getattribute__',
                       'get_cash;order_volume', 'GET_CASH', '', None, [], {}]:
            with self.subTest(method=method), self.assertRaises(Blocked): self.read(method)
        self.assertEqual(self.sdk.read_calls, [])

    def test_implicit_default_accounts_rejected(self):
        for account in [None, '', 'default', 'other-account', True, ['fixture-stock-1']]:
            with self.subTest(account=account), self.assertRaises(Blocked): self.read(account=account)
        with self.assertRaises(Blocked): self.gateway.read('get_cash', grant=self.grant)
        self.assertEqual(self.sdk.read_calls, [])

    def test_unconfirmed_or_mismatched_authorization(self):
        for identity, consent in [(APPROVED_FIXTURE, False), (None, True),
                (FixtureIdentity('actual-account'), True)]:
            with self.assertRaises(Blocked): self.gateway.authorize(identity=identity, confirmed=consent)

    def test_live_sim_labels_are_not_account_proof(self):
        self.assertEqual(REAL_ACCOUNT_TYPE_ALLOWLIST, ())
        for label in ['SIM', 'REAL', 'MODE_LIVE', True]:
            self.sdk.reported_status = {'account_type': label, 'logged_in': True}
            self.sdk.switch_identity(FixtureIdentity('actual-account'))
            with self.assertRaises(Blocked): self.gateway.authorize(identity=self.sdk.identity, confirmed=True)
            with self.assertRaises(Blocked): self.read()
        self.assertEqual(self.sdk.read_calls, [])

    def test_wrong_environment_and_account_kind(self):
        for identity in [FixtureIdentity('fixture-stock-1', 'REAL'),
                         FixtureIdentity('fixture-stock-1', fixture_account_kind='SIM'),
                         FixtureIdentity('fixture-stock-1', fixture_account_kind='REAL')]:
            self.sdk.switch_identity(identity)
            with self.assertRaises(Blocked): self.read()
        self.assertEqual(self.sdk.read_calls, [])

    def test_old_grant_after_account_switch_and_return(self):
        self.sdk.switch_identity(FixtureIdentity('other-account'))
        with self.assertRaises(Blocked): self.read()
        self.sdk.switch_identity(APPROVED_FIXTURE)
        with self.assertRaises(Blocked): self.read()
        fresh = self.gateway.authorize(identity=APPROVED_FIXTURE, confirmed=True)
        self.assertTrue(self.read(grant=fresh)['synthetic'])

    def test_expiry_boundary_and_old_authorization_replay(self):
        self.clock.now = 9
        self.assertTrue(self.read()['synthetic'])
        self.clock.now = 10
        for _ in range(2):
            with self.assertRaises(Blocked): self.read()

    def test_clock_reversal_rejected(self):
        self.clock.now = 5
        self.read()
        self.clock.now = 4
        with self.assertRaises(Blocked): self.read()

    def test_forged_or_cross_dispatcher_grants_rejected(self):
        forged = replace(self.grant, expires_at=1000)
        with self.assertRaises(Blocked): self.read(grant=forged)
        other = ReadOnlyDispatcher(self.sdk, enabled=True, clock=self.clock)
        with self.assertRaises(Blocked): other.read('get_cash', account='fixture-stock-1', grant=self.grant)
        self.assertEqual(self.sdk.read_calls, [])

    def test_real_like_or_subclass_sdk_not_called(self):
        class RealLike:
            account_type = 'SIM'
            identity = APPROVED_FIXTURE
            def __getattr__(self, name): raise AssertionError('must not access SDK methods')
        class FakeSubclass(ReadFakeSDK): pass
        for sdk in [RealLike(), FakeSubclass()]:
            g = ReadOnlyDispatcher(sdk, enabled=True)
            with self.assertRaises(Blocked): g.authorize(identity=APPROVED_FIXTURE, confirmed=True)

    def test_forged_return_account_or_simulation_flag(self):
        for reply in [{'account_id': 'actual-account', 'synthetic': True, 'fixture_cash': '1000.00'},
                      {'account_id': 'fixture-stock-1', 'synthetic': False, 'fixture_cash': '1000.00'},
                      {'account_id': 'fixture-stock-1', 'account_type': 'SIM', 'fixture_cash': '1000.00'}]:
            self.sdk.forge_result = reply
            with self.assertRaises(Blocked): self.read()

    def test_instance_method_override_cannot_redirect_dispatch(self):
        self.sdk.cash_for = self.sdk.order_volume
        self.assertTrue(self.read()['synthetic'])
        self.assertEqual(self.sdk.read_calls, [('cash', 'fixture-stock-1')])

    def test_account_changes_during_read_response_not_released(self):
        original = ReadFakeSDK.cash_for
        def switched(sdk, account):
            result = original(sdk, account)
            sdk.switch_identity(FixtureIdentity('actual-account'))
            return result
        ReadFakeSDK.cash_for = switched
        try:
            with self.assertRaises(Blocked): self.read()
        finally:
            ReadFakeSDK.cash_for = original


if __name__ == '__main__':
    unittest.main()
