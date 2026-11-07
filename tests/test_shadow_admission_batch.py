"""One-call deduplication must not become a reusable admission credential."""
import copy
from collections import Counter

import pytest
from fastapi import HTTPException

from apps.api import shadow_admission as admission
from apps.api.core import database
from tests.test_shadow_receipt_cutoff import prepare_received
from tests.test_shadow_receipt_ancestry import extend_and_select
from test_cont50_data_continuity import ok, post


def node(identifier, parent=None):
    return {'id': identifier, 'content_sha256': 'hash-' + identifier,
        'paged_ingestion_lineage': {'source_version_id': 'source', 'source_sha256': 'source-hash',
            'scope_id': 'scope', 'reference_sha256': 'reference-hash',
            'parent_dataset_id': parent, 'parent_sha256': 'hash-' + parent if parent else None}}


def stub_validated_nodes(monkeypatch, nodes):
    calls = Counter()
    def read(var, identifier):
        calls[identifier] += 1
        return copy.deepcopy(nodes[identifier])
    monkeypatch.setattr(admission, '_admit_one_snapshot', read)
    return calls


def test_shared_nodes_once_per_call_but_roots_keep_order_and_duplicates(monkeypatch):
    nodes = {'a': node('a'), 'b': node('b', 'a'), 'c': node('c', 'b')}
    calls = stub_validated_nodes(monkeypatch, nodes)
    roots = ['a', 'c', 'b', 'c']
    assert admission.admit_snapshots(None, roots) == [nodes[k] for k in roots]
    assert calls == Counter(a=1, b=1, c=1)
    assert admission.admit_snapshots(None, roots) == [nodes[k] for k in roots]
    assert calls == Counter(a=2, b=2, c=2)


@pytest.mark.parametrize('field', ['parent_sha256', 'source_version_id', 'source_sha256', 'scope_id', 'reference_sha256'])
def test_cached_parent_does_not_skip_each_edge_binding(monkeypatch, field):
    nodes = {'a': node('a'), 'b': node('b', 'a')}
    nodes['b']['paged_ingestion_lineage'][field] = 'conflicting-binding'
    calls = stub_validated_nodes(monkeypatch, nodes)
    with pytest.raises(HTTPException) as caught:
        admission.admit_snapshots(None, ['a', 'b'])
    assert caught.value.detail['code'] == 'SHADOW_PAGED_PARENT_BINDING_MISMATCH'
    assert calls == Counter(a=1, b=1)


def test_cached_short_chain_cannot_truncate_later_depth_budget(monkeypatch):
    calls = stub_validated_nodes(monkeypatch, {'a': node('a'), 'b': node('b', 'a'), 'c': node('c', 'b')})
    monkeypatch.setattr(admission, 'MAX_PAGED_SNAPSHOTS', 2)
    with pytest.raises(HTTPException) as caught:
        admission.admit_snapshots(None, ['a', 'b', 'c'])
    assert caught.value.detail['code'] == 'SHADOW_PAGED_ANCESTRY_BUDGET'
    assert calls == Counter(a=1, b=1, c=1)


def test_cached_nodes_do_not_hide_cycle_or_leak_partial_success(monkeypatch):
    nodes = {'ok': node('ok'), 'a': node('a', 'b'), 'b': node('b', 'a')}
    calls = stub_validated_nodes(monkeypatch, nodes)
    with pytest.raises(HTTPException) as caught:
        admission.admit_snapshots(None, ['ok', 'a'])
    assert caught.value.detail['code'] == 'SHADOW_PAGED_ANCESTRY_CYCLE'
    assert calls == Counter(ok=1, a=1, b=1)
    assert admission.admit_snapshots(None, ['ok']) == [nodes['ok']]
    assert calls['ok'] == 2  # Failure left no reusable cache.


@pytest.mark.parametrize('fault', ['raw_corruption', 'withdraw_restore'])
def test_actual_batch_rechecks_retained_evidence_on_next_call(client, app, monkeypatch, fault):
    f, _, source, _, receipt, parent, _ = prepare_received(client, app, monkeypatch, offset=0)
    _, _, _, child = extend_and_select(client, app, f, source, parent)
    ids = [parent['dataset_id'], child['dataset_id'], parent['dataset_id']]
    original = admission._admit_one_snapshot
    calls = Counter()
    def counted(var, identifier):
        calls[identifier] += 1
        return original(var, identifier)
    monkeypatch.setattr(admission, '_admit_one_snapshot', counted)
    with database(app.state.var_dir):
        assert [r['id'] for r in admission.admit_snapshots(app.state.var_dir, ids)] == ids
    assert calls == Counter({parent['dataset_id']: 1, child['dataset_id']: 1})
    if fault == 'raw_corruption':
        (app.state.var_dir / 'raw_inputs' / (receipt['raw_sha256'] + '.bin')).write_bytes(b'new synthetic test corruption')
        expected = 'RAW_INTEGRITY'
    else:
        event = ok(post(client, f'/data/source-versions/{source["id"]}/withdraw',
                        {'expected_event_id': None, 'reason': 'synthetic batch invalidation'}))
        ok(post(client, f'/data/source-versions/{source["id"]}/restore',
                {'expected_event_id': event['id'], 'reason': 'cannot reuse prior successful check'}))
        expected = 'SOURCE_VERSION_CHANGED'
    with database(app.state.var_dir), pytest.raises(HTTPException) as caught:
        admission.admit_snapshots(app.state.var_dir, ids)
    assert caught.value.detail['code'] == expected
    assert calls[parent['dataset_id']] == 2
