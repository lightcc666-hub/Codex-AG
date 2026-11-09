"""Offline preparation ONLY. No SDK import, credentials, network, or durable ledger.

FixtureIdentity fields are our test contract, NOT gm/gmtrade response fields.
Exact FakeSDK type checking prevents accidental injection of a real SDK; this is
not a sandbox for hostile Python code. Never connect this module to real orders.
"""
from dataclasses import dataclass
from decimal import Decimal, InvalidOperation
import hashlib
import json
import re

OFFICIAL_ACCOUNT_TYPE_ALLOWLIST = ()  # No documented machine-verifiable proof.
OFFICIAL_SIMULATION_ENDPOINT_REFERENCE = "api.myquant.cn:9000"  # Never contacted.


class Blocked(ValueError):
    pass


@dataclass(frozen=True)
class FixtureIdentity:
    fixture_account_id: str
    fixture_environment: str = "FAKE_ONLY"
    fixture_account_kind: str = "SYNTHETIC_STOCK"


APPROVED_FIXTURE = FixtureIdentity("fixture-stock-1")
FIXTURE_ALLOWLIST = frozenset({APPROVED_FIXTURE})


class FakeSDK:
    """Local memory only; no imports, login, endpoint setter or transport."""
    def __init__(self, identity=APPROVED_FIXTURE):
        self.identity = identity
        self.calls = []

    def order_volume(self, *, symbol, volume, side, order_type,
                     position_effect, price, account):
        # Parameter names mirror official gmtrade's documented order_volume.
        request = dict(symbol=symbol, volume=volume, side=side,
                       order_type=order_type, position_effect=position_effect,
                       price=price, account=account)
        self.calls.append(request)
        return {"fixture_receipt": len(self.calls), "synthetic": True,
                "account_id": account, "status": "LOCAL_FAKE_ACK_NO_FILL"}


class OfflineAdapter:
    def __init__(self, sdk=None, *, enabled=False, approved_identity=None):
        self._sdk = sdk
        self._enabled = enabled
        self._identity = approved_identity
        self._receipts = {}

    def _guard(self, identity, mode, confirmed):
        if self._enabled is not True or confirmed is not True:
            raise Blocked("DEFAULT_DISABLED_OR_NOT_CONFIRMED")
        if type(self._sdk) is not FakeSDK:
            raise Blocked("ONLY_EXACT_LOCAL_FAKE_SDK_ALLOWED")
        if type(identity) is not FixtureIdentity or type(self._identity) is not FixtureIdentity:
            raise Blocked("UNVERIFIED_IDENTITY")
        if (identity not in FIXTURE_ALLOWLIST or identity != self._identity
                or self._sdk.identity != self._identity):
            raise Blocked("IDENTITY_CHANGED_OR_NOT_ALLOWLISTED")
        if mode != "FAKE_SIMULATION":
            raise Blocked("UNVERIFIED_MODE")

    def simulate(self, request_id, *, identity, mode, confirmed=False,
                 symbol="SHSE.600000", volume=100, price="10.00"):
        self._guard(identity, mode, confirmed)
        if not isinstance(request_id, str) or not re.fullmatch(r"fixture-[a-z0-9-]{1,48}", request_id):
            raise Blocked("INVALID_FIXTURE_REQUEST_ID")
        if (type(volume) is not int or volume <= 0 or volume > 10000
                or volume % 100 != 0 or symbol not in {"SHSE.600000", "SZSE.000001"}):
            raise Blocked("OUTSIDE_SMALL_FIXTURE_SCOPE")
        if not isinstance(price, str) or len(price) > 20:
            raise Blocked("INVALID_PRICE")
        try:
            number = Decimal(price)
            if not number.is_finite() or not 0 < number <= 1000:
                raise Blocked("INVALID_PRICE")
            number = number.quantize(Decimal("0.01"))
            if number != Decimal(price):
                raise Blocked("PRICE_REQUIRES_EXACT_CENTS")
        except InvalidOperation:
            raise Blocked("INVALID_PRICE") from None
        # Official gmtrade enums: Buy=1, Limit=1, Open=1. Buy-only fixture.
        body = dict(symbol=symbol, volume=volume, side=1, order_type=1,
                    position_effect=1, price=float(number),
                    account=identity.fixture_account_id)
        digest = hashlib.sha256(json.dumps(body, sort_keys=True).encode()).hexdigest()
        if request_id in self._receipts:
            old_digest, receipt = self._receipts[request_id]
            if old_digest != digest:
                raise Blocked("SAME_REQUEST_DIFFERENT_BODY")
            return dict(receipt)
        receipt = self._sdk.order_volume(**body)
        self._receipts[request_id] = (digest, dict(receipt))
        return dict(receipt)
