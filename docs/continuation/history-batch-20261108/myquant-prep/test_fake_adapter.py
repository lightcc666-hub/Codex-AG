import unittest
from fake_adapter import (APPROVED_FIXTURE, OFFICIAL_ACCOUNT_TYPE_ALLOWLIST,
                          Blocked, FakeSDK, FixtureIdentity, OfflineAdapter)


class AdapterTests(unittest.TestCase):
    def setUp(self):
        self.sdk = FakeSDK()
        self.adapter = OfflineAdapter(self.sdk, enabled=True,
                                      approved_identity=APPROVED_FIXTURE)

    def call(self, **changes):
        args = dict(identity=APPROVED_FIXTURE, mode="FAKE_SIMULATION", confirmed=True)
        args.update(changes)
        return self.adapter.simulate("fixture-one", **args)

    def test_default_disabled(self):
        self.adapter = OfflineAdapter(self.sdk, approved_identity=APPROVED_FIXTURE)
        with self.assertRaises(Blocked): self.call()
        self.assertEqual(self.sdk.calls, [])

    def test_no_consent(self):
        with self.assertRaises(Blocked): self.call(confirmed=False)
        self.assertEqual(self.sdk.calls, [])

    def test_exact_fake_only_no_duck_typing(self):
        class PretendReal:
            def order_volume(self, **kwargs): raise AssertionError("must not call")
        self.adapter = OfflineAdapter(PretendReal(), enabled=True,
                                      approved_identity=APPROVED_FIXTURE)
        with self.assertRaises(Blocked): self.call()

    def test_modes_are_not_account_proof(self):
        for mode in ["MODE_LIVE", "MODE_BACKTEST", "LIVE", "SIM", None]:
            with self.subTest(mode=mode), self.assertRaises(Blocked): self.call(mode=mode)
        self.assertEqual(self.sdk.calls, [])

    def test_unknown_and_real_identity(self):
        for identity in [None, {}, FixtureIdentity("actual-account"),
                         FixtureIdentity("fixture-stock-1", fixture_account_kind="REAL"),
                         FixtureIdentity("fixture-stock-1", fixture_environment="TERMINAL")]:
            with self.subTest(identity=identity), self.assertRaises(Blocked):
                self.call(identity=identity)
        self.assertEqual(self.sdk.calls, [])
        self.assertEqual(OFFICIAL_ACCOUNT_TYPE_ALLOWLIST, ())

    def test_identity_change_before_replay(self):
        self.call()
        self.sdk.identity = FixtureIdentity("other-account")
        with self.assertRaises(Blocked): self.call()
        self.assertEqual(len(self.sdk.calls), 1)

    def test_explicit_account_and_symbolic_outcome(self):
        result = self.call()
        self.assertEqual(self.sdk.calls[0]["account"], "fixture-stock-1")
        self.assertEqual(self.sdk.calls[0]["side"], 1)
        self.assertEqual(result["status"], "LOCAL_FAKE_ACK_NO_FILL")
        self.assertTrue(result["synthetic"])

    def test_same_key_same_body_no_second_fake_call(self):
        first = self.call()
        first["status"] = "caller mutation"
        second = self.call()
        self.assertEqual(second["status"], "LOCAL_FAKE_ACK_NO_FILL")
        self.assertEqual(len(self.sdk.calls), 1)

    def test_same_key_different_body_rejected(self):
        self.call()
        with self.assertRaises(Blocked): self.call(volume=200)
        self.assertEqual(len(self.sdk.calls), 1)

    def test_invalid_orders_no_fake_call(self):
        for args in [dict(volume=True), dict(volume=1), dict(volume=10100),
                     dict(symbol="SHSE.688001"), dict(price="NaN"),
                     dict(price="Infinity"), dict(price="0"), dict(price="1.001"),
                     dict(price="1e999999"), dict(price=10.0)]:
            with self.subTest(args=args), self.assertRaises(Blocked): self.call(**args)
        self.assertEqual(self.sdk.calls, [])


if __name__ == "__main__":
    unittest.main()
