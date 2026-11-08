import json
from pathlib import Path
import sqlite3
import sys

import pytest

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import optimized as p
from test_optimized import case, reserve, committed_counts


def test_head_reused_only_after_complete_history_and_within_transaction(case, monkeypatch):
    c, _, _, _, account = case
    for run, day in [('one', '2025-01-06'), ('two', '2025-01-07')]:
        reserve(case, day, run); p.execute(c, run)
    packet = json.loads(reserve(case, '2025-01-08', 'three'))
    original = p.base.load; calls = []
    def count(conn, binding, meter):
        calls.append(binding['run_id'])
        return original(conn, binding, meter)
    monkeypatch.setattr(p.base, 'load', count)
    with pytest.raises(p.w.Rejected, match='PARENT_REUSE_TRANSACTION'):
        p.parent(c, packet, p.base.Work())
    c.execute('BEGIN')
    try:
        _, _, _, raw, full = p.parent(c, packet, p.base.Work())
        assert calls == ['two', 'one']  # neither a second load nor last ancestor
        assert full['business_date'] == '2025-01-07' and raw == p.w.canonical(full)
    finally:
        c.rollback()


@pytest.mark.parametrize('stage', ['after_compute', 'before_compute'])
def test_no_cross_transaction_cache_of_persisted_bytes(case, stage):
    c, path, _, _, _ = case
    reserve(case); p.execute(c, 'one'); reserve(case, '2025-01-07', 'two')
    before = committed_counts(c)
    def corrupt(where, conn):
        if where != stage: return
        other = p.connect(path)
        try:
            key, packed = other.execute('SELECT sha,packed FROM chunks LIMIT 1').fetchone()
            changed = packed[:-1] + bytes([packed[-1] ^ 1])  # equal length
            other.execute('BEGIN IMMEDIATE')
            other.execute('DROP TRIGGER chunks_no_update')
            other.execute('UPDATE chunks SET packed=? WHERE sha=?', (changed, key))
            other.execute(p.base.DDL['chunks_no_update']); other.commit()
        finally: other.close()
    with pytest.raises(p.w.Rejected): p.execute(c, 'two', fault=corrupt)
    assert committed_counts(c) == before
    assert c.execute('SELECT status FROM prestate_requests WHERE run="two"').fetchone()[0] == 'RUNNING'


def test_previous_version_store_marker_is_not_accepted(case):
    c, path, *_ = case
    before = list(c.execute('SELECT * FROM marker'))
    old = p.module('old_contract_marker_test', HERE.parent / 'committed-prestate-20261108/contract.py')
    # connect would change PRAGMAs; call schema on a read-only connection instead.
    with sqlite3.connect(path.as_uri() + '?mode=ro', uri=True) as reader:
        with pytest.raises(p.w.Rejected, match='CAS_SCHEMA'): old.base.schema(reader)
    assert list(c.execute('SELECT * FROM marker')) == before


@pytest.mark.parametrize('name', ['optimized.py', 'storage.py'])
def test_new_source_identity_is_bound_to_context(case, monkeypatch, name):
    c, *_ = case; reserve(case)
    key = next(k for k in p.SOURCES if k.endswith('/prestate-bounded-reuse-20261108/' + name))
    monkeypatch.setitem(p.SOURCES, key, '0' * 64)
    with pytest.raises(p.w.Rejected, match='REUSE_CODE_CHANGED'): p.execute(c, 'one')
    assert c.execute('SELECT status FROM prestate_requests').fetchone()[0] == 'READY'


def test_reference_budget_still_exact_and_shared(case):
    c, *_ = case; reserve(case)
    stats = p.execute(c, 'one')[3]
    assert stats['reference_operations'] > 0
    meter = p.base.Work(); limit = (p.base.MAX_TASKS + 3) * p.base.MAX_REFS
    assert limit == 1608
    meter.take(refs=limit)
    with pytest.raises(p.w.Rejected, match='AUDIT_WORK_BUDGET'): meter.take(refs=1)
    assert meter.references == limit


def test_captured_head_not_used_when_earlier_ancestor_is_corrupt(case):
    c, _, _, _, _ = case
    reserve(case); p.execute(c, 'one')
    reserve(case, '2025-01-07', 'two'); p.execute(c, 'two')
    packet = json.loads(reserve(case, '2025-01-08', 'three'))
    before = committed_counts(c)
    c.execute('DROP TRIGGER commits_no_update')
    c.execute('UPDATE commits SET receipt=? WHERE run="one"', (b'{}',))
    c.execute(p.base.DDL['commits_no_update'])
    c.execute('BEGIN')
    try:
        with pytest.raises(p.w.Rejected): p.parent(c, packet, p.base.Work())
    finally: c.rollback()
    assert committed_counts(c) == before
