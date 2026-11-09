"""Fake-only read dispatch; no broker SDK, network, credentials or app imports.

Reuses existing fixture types in place; deliberately no general SDK adapter.
This is accidental-routing protection, not a sandbox for hostile Python code.
"""
from dataclasses import dataclass
import hashlib
import importlib.util
from pathlib import Path
import sys

BASE_SOURCE = Path(__file__).resolve().parents[2] / 'history-batch-20261108/myquant-prep/fake_adapter.py'
BASE_SHA256 = '1cfb6b0fd72993c30846cfa7057a90b6897e19d419cb17ddd3f7d632119bf6e2'
if hashlib.sha256(BASE_SOURCE.read_bytes()).hexdigest() != BASE_SHA256:
    raise RuntimeError('FIXTURE_SOURCE_CHANGED')
sys.dont_write_bytecode = True
spec = importlib.util.spec_from_file_location('_existing_myquant_fixture', BASE_SOURCE)
base = importlib.util.module_from_spec(spec)
sys.modules[spec.name] = base
spec.loader.exec_module(base)
Blocked = base.Blocked
FixtureIdentity = base.FixtureIdentity
APPROVED_FIXTURE = base.APPROVED_FIXTURE
REAL_ACCOUNT_TYPE_ALLOWLIST = base.OFFICIAL_ACCOUNT_TYPE_ALLOWLIST  # Still empty.


class ReadFakeSDK(base.FakeSDK):
    """Only fixture methods; explicit-account signatures are OUR test contract."""
    def __init__(self, identity=APPROVED_FIXTURE, reported_status=None):
        super().__init__(identity)
        self.generation = 1
        self.reported_status = reported_status  # Untrusted labels, never authority.
        self.read_calls = []
        self.cancel_calls = []
        self.forge_result = None

    def switch_identity(self, identity):
        self.identity = identity
        self.generation += 1

    def cash_for(self, account):
        self.read_calls.append(('cash', account))
        return self.forge_result if self.forge_result is not None else {
            'account_id': account, 'synthetic': True, 'fixture_cash': '1000.00'}

    def positions_for(self, account):
        self.read_calls.append(('positions', account))
        return self.forge_result if self.forge_result is not None else {
            'account_id': account, 'synthetic': True, 'fixture_positions': []}

    def order_cancel(self, *args, **kwargs):
        self.cancel_calls.append((args, kwargs))
        raise AssertionError('READ_DISPATCH_MUST_NEVER_CANCEL')


@dataclass(frozen=True)
class ReadGrant:
    serial: int
    identity: FixtureIdentity
    generation: int
    issued_at: int
    expires_at: int


class FixtureClock:
    """Injected synthetic clock, not a real credential expiry implementation."""
    def __init__(self):
        self.now = 0


class ReadOnlyDispatcher:
    def __init__(self, sdk=None, *, enabled=False, clock=None):
        self._sdk = sdk
        self._enabled = enabled
        self._clock = clock if clock is not None else FixtureClock()
        self._grants = {}
        self._last_now = -1

    def _identity_guard(self):
        if self._enabled is not True:
            raise Blocked('DEFAULT_DISABLED')
        if type(self._sdk) is not ReadFakeSDK or type(self._clock) is not FixtureClock:
            raise Blocked('EXACT_LOCAL_FAKE_ONLY')
        identity = self._sdk.identity
        if type(identity) is not FixtureIdentity or identity not in base.FIXTURE_ALLOWLIST:
            raise Blocked('NO_VERIFIED_ACCOUNT_IDENTITY')
        if type(self._sdk.generation) is not int or self._sdk.generation < 1:
            raise Blocked('INVALID_FIXTURE_GENERATION')
        now = self._clock.now
        if type(now) is not int or now < self._last_now:
            raise Blocked('INVALID_OR_REVERSED_FIXTURE_CLOCK')
        self._last_now = now
        return identity, now

    def authorize(self, *, identity, confirmed=False, lifetime=10):
        current, now = self._identity_guard()
        if confirmed is not True or type(identity) is not FixtureIdentity or identity != current:
            raise Blocked('EXPLICIT_MATCHING_IDENTITY_REQUIRED')
        if type(lifetime) is not int or not 1 <= lifetime <= 30:
            raise Blocked('INVALID_SHORT_FIXTURE_LIFETIME')
        if len(self._grants) >= 32:
            raise Blocked('SMALL_FIXTURE_GRANT_LIMIT')
        grant = ReadGrant(len(self._grants) + 1, identity, self._sdk.generation, now, now + lifetime)
        self._grants[grant.serial] = grant
        return grant

    def read(self, method, *, account=None, grant=None):
        # No arbitrary getattr, keyword forwarding, default-account fallback,
        # method aliases, login, endpoint setters, orders or cancellation.
        if type(method) is not str or method not in ('get_cash', 'get_positions'):
            raise Blocked('METHOD_NOT_READ_ALLOWLISTED')
        identity, now = self._identity_guard()
        if type(account) is not str or account != identity.fixture_account_id:
            raise Blocked('EXPLICIT_EXACT_ACCOUNT_REQUIRED')
        if (type(grant) is not ReadGrant or self._grants.get(grant.serial) is not grant
                or grant.identity != identity or grant.generation != self._sdk.generation
                or not grant.issued_at <= now < grant.expires_at):
            raise Blocked('STALE_FORGED_OR_OTHER_SCOPE_GRANT')
        # Fixed trusted function references, not SDK attributes named by caller.
        fn = ReadFakeSDK.cash_for if method == 'get_cash' else ReadFakeSDK.positions_for
        result = fn(self._sdk, account)
        # Recheck scope after response; labels in reported_status confer nothing.
        after, end_now = self._identity_guard()
        if after != identity or self._sdk.generation != grant.generation or end_now >= grant.expires_at:
            raise Blocked('IDENTITY_OR_GRANT_CHANGED_DURING_READ')
        if (type(result) is not dict or result.get('account_id') != account
                or result.get('synthetic') is not True):
            raise Blocked('FAKE_RESULT_SCOPE_MISMATCH')
        # Small fixed schemas avoid forwarding arbitrary SDK objects/capabilities.
        if method == 'get_cash':
            if result.get('fixture_cash') != '1000.00':
                raise Blocked('UNEXPECTED_FAKE_CASH')
            return {'account_id': account, 'synthetic': True, 'fixture_cash': '1000.00'}
        if result.get('fixture_positions') != []:
            raise Blocked('UNEXPECTED_FAKE_POSITIONS')
        return {'account_id': account, 'synthetic': True, 'fixture_positions': []}
