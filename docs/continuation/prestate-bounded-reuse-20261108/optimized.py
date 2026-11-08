"""Independent synthetic reference version; no application activation/migration.

Reuse is confined to one transaction. Every subsequent publication and replay
still reads and verifies the complete current chain and current controls.
"""
import hashlib
import importlib.util
import json
from pathlib import Path
from contextvars import ContextVar

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
SOURCES = {}


def module(name, path):
    spec = importlib.util.spec_from_file_location(name, path)
    value = importlib.util.module_from_spec(spec)
    raw = path.read_bytes()
    SOURCES[str(path.relative_to(ROOT))] = hashlib.sha256(raw).hexdigest()
    exec(compile(raw, str(path), 'exec'), value.__dict__)
    return value


p = module('reuse_private_contract', HERE.parent / 'committed-prestate-20261108/contract.py')
storage = module('reuse_private_storage', HERE / 'storage.py')
base = p.base
w = p.w
p.CONTRACT = 'ISOLATED_COMMITTED_PRESTATE_REUSE_V2'
base.CONTRACT = 'ISOLATED_COMMITTED_PRESTATE_REUSE_STORE_V2'
SOURCES[str(Path(__file__).relative_to(ROOT))] = w.sha(Path(__file__).read_bytes())
old_identity = p.code_identity


def code_identity():
    prior = old_identity()
    w.require(all(w.sha((ROOT / path).read_bytes()) == sha for path, sha in SOURCES.items()),
              'REUSE_CODE_CHANGED')
    return w.digest({'prior': prior, 'reuse_sources': SOURCES})


p.code_identity = code_identity


def parent(c, packet, meter):
    w.require(c.in_transaction, 'PARENT_REUSE_TRANSACTION')
    account = packet['scope']['account_id']
    meta, frozen, rows = p.context(c, account, meter)
    w.require(meta['context_sha256'] == packet['context_ref']
              and meta['strategy_id'] == packet['scope']['strategy_id'], 'REQUEST_CONTEXT')
    captured = []

    def capture_first(binding, raw, receipt):
        if not captured:
            # history supplies detached metadata and immutable bytes. These
            # are not used until ALL ancestors and the ledger have passed.
            captured.append((binding, raw, receipt))

    head = base.history(c, account, meter, capture_first)
    w.require((head['commit_sha256'] if head else None) == packet['parent_ref'], 'CURRENT_HEAD_REQUIRED')
    if head:
        w.require(len(captured) == 1, 'PARENT_TASK')
        binding, raw, receipt = captured[0]
        w.require(binding['run_id'] == head['run_id'] and binding['account_id'] == account
                  and binding['strategy_id'] == meta['strategy_id']
                  and binding['frozen_sha256'] == meta['frozen_sha256']
                  and receipt['commit_sha256'] == packet['parent_ref'], 'PARENT_SCOPE')
        # Canonical bytes, schema and digest were validated by history/load.
        # Charge this extra parse; do not claim that allocation disappeared.
        w.require(type(raw) is bytes and 0 < len(raw) <= w.MAX_RAW_BYTES, 'PARENT_BYTES')
        meter.take(expanded=len(raw))
        full = json.loads(raw)
        day_index = frozen['session_dates'].index(binding['trade_date']) + 1
    else:
        w.require(not captured, 'PARENT_TASK')
        raw = full = None
        day_index = frozen['session_dates'].index(meta['start_date'])
    w.require(day_index < len(frozen['session_dates'])
              and frozen['session_dates'][day_index] == packet['day'], 'NEXT_SESSION')
    return meta, frozen, rows, raw, full


p.parent = parent
base.commit = lambda c, manifest, frames, binding, mode, **kw: storage.commit(base, c, manifest, frames, binding, mode, **kw)

# Observability only. Work.take and ALL existing limits remain unchanged.
observed = ContextVar('reference_reuse_observed_work', default=None)
OriginalWork = p._Work


class Work(OriginalWork):
    def __init__(self):
        super().__init__()
        bucket = observed.get()
        if bucket is not None:
            bucket.append(self)


p._Work = Work


def execute(*args, **kwargs):
    meters = []
    token = observed.set(meters)
    try:
        raw, value, receipt, stats = p.execute(*args, **kwargs)
        w.require(len(meters) == 1, 'SHARED_EXECUTION_METER')
        return raw, value, receipt, {**stats, 'reference_operations': meters[0].references}
    finally:
        observed.reset(token)


def __getattr__(name):
    return getattr(p, name)
