"""Actual local synthetic ingestion stores; no market/provider or real shadow IO."""
import copy
import json
from datetime import timedelta
from pathlib import Path

import pytest

from apps.api import data_continuity as paging, raw_inputs
from apps.api.core import digest, database
from apps.api.data import aware
from apps.api.shadow_receipt_readiness import inspect_synthetic_receipts
from test_cont50_data_continuity import setup_source, plan_run, accept_all, post, ok, page_body


def prepared(client, *, mutate=None):
    source, rows = setup_source(client)
    if mutate:
        mutate(rows)
    run, content, _ = plan_run(client, source, [rows])
    receipts = accept_all(client, run, content)
    cutoff = (aware(receipts[0]['received_at'])+timedelta(seconds=1)).isoformat()
    return source, run, receipts[0], cutoff, content


def assess(app, run, cutoff):
    result = inspect_synthetic_receipts(app.state.var_dir, run['id'], decision_at=cutoff)
    assert result['effective_day_increment'] == 0
    assert result['real_shadow_start'] == 'BLOCKED'
    assert result['live_permission'] is False
    assert result['real_data_authorization'] == 'UNVERIFIED'
    if not result['binding_checks_passed']:
        assert result['row_bindings'] == [] and result['bindings_sha256'] is None
    return result


def store_hashes(var):
    # Compare committed SQLite contents including WAL, not reader slots or the
    # existence of empty/checkpointed sidecars. Raw evidence remains byte-bound.
    import sqlite3
    result={}
    for p in Path(var).rglob('*'):
        if not p.is_file():continue
        if p.name.endswith(('-shm','-wal')) and p.with_name(p.name[:-4]).suffix=='.sqlite':continue
        if p.suffix=='.sqlite':
            connection=sqlite3.connect(p.as_uri()+'?mode=ro',uri=True)
            try:result[str(p.relative_to(var))]=digest('\n'.join(connection.iterdump()))
            finally:connection.close()
        else:result[str(p.relative_to(var))]=digest(p.read_bytes())
    return result


def test_persisted_receipt_raw_and_declared_availability_bind_read_only(client, app):
    source, run, receipt, cutoff, _ = prepared(client)
    before = store_hashes(app.state.var_dir)
    result = assess(app, run, cutoff)
    assert result['binding_checks_passed'], result
    assert len(result['row_bindings']) == 3
    for row in result['row_bindings']:
        assert row['raw_sha256'] == receipt['raw_sha256']
        assert row['page_receipt_sha256'] == digest(paging.receipt(app.state.var_dir, run['id'], 0))
        assert row['source_version_id'] == source['id']
        assert aware(row['effective_available_at']) == aware(receipt['received_at'])
        assert aware(row['declared_available_at']) < aware(row['server_received_at'])
        assert row['binding_sha256'] == digest({k:v for k,v in row.items() if k != 'binding_sha256'})
    assert before == store_hashes(app.state.var_dir)
    assert result == assess(app, run, cutoff)


def test_imported_ingestion_timestamp_cannot_backdate_local_receipt(client, app):
    _, run, receipt, cutoff, _ = prepared(client, mutate=lambda rows: [r.update(ingested_at=r['available_at']) for r in rows])
    result = assess(app, run, cutoff)
    assert result['binding_checks_passed']
    assert all(aware(row['effective_available_at']) == aware(receipt['received_at']) for row in result['row_bindings'])


def test_historical_cutoff_cannot_use_newly_received_original(client, app):
    _, run, receipt, _, _ = prepared(client)
    before = (aware(receipt['received_at'])-timedelta(microseconds=1)).isoformat()
    assert 'RECEIVED_AFTER_DIAGNOSTIC_CUTOFF' in assess(app, run, before)['binding_errors']
    assert assess(app, run, receipt['received_at'])['binding_checks_passed']


def test_future_available_at_blocks_even_after_receipt(client, app):
    source, rows = setup_source(client)
    for row in rows: row['available_at'] = '2098-01-01T16:00:00+08:00'
    run, contents, _ = plan_run(client, source, [rows])
    response = post(client, f'/data/paged-runs/{run["id"]}/pages/0', page_body(contents[0], 0))
    assert response.status_code == 422
    assert response.json()['error']['code'] == 'DATA_QUALITY_FAILED'
    # The existing importer already rejects publication later than reception;
    # the bridge cannot invent a receipt for this rejected page.
    assert not assess(app, run, '2098-01-02T00:00:00Z')['binding_checks_passed']


def test_retry_keeps_first_persisted_receipt(client, app):
    _, run, receipt, cutoff, content = prepared(client)
    first = assess(app, run, cutoff)
    replay = ok(post(client, f'/data/paged-runs/{run["id"]}/pages/0', page_body(content[0], 0)))
    assert replay['duplicate'] and replay['received_at'] == receipt['received_at']
    assert assess(app, run, cutoff)['bindings_sha256'] == first['bindings_sha256']


def test_withdrawal_and_restore_cannot_reactivate_old_receipts(client, app):
    source, run, _, cutoff, _ = prepared(client)
    revoked = ok(post(client, f'/data/source-versions/{source["id"]}/withdraw', {'expected_event_id':None,'reason':'synthetic revoke'}))
    assert 'SOURCE_UNAVAILABLE' in assess(app, run, cutoff)['binding_errors']
    ok(post(client, f'/data/source-versions/{source["id"]}/restore', {'expected_event_id':revoked['id'],'reason':'synthetic restoration'}))
    assert 'SOURCE_VERSION_CHANGED' in assess(app, run, cutoff)['binding_errors']


def test_expiry_rechecks_current_source_not_historical_cutoff(client, app, monkeypatch):
    _, run, _, cutoff, _ = prepared(client)
    monkeypatch.setattr(paging, 'now', lambda:'2100-01-01T00:00:00Z')
    assert 'SOURCE_UNAVAILABLE' in assess(app, run, cutoff)['binding_errors']


@pytest.mark.parametrize('artifact', ['raw', 'normalized'])
def test_corrupt_bytes_fail_closed(client, app, artifact):
    _, run, receipt, cutoff, _ = prepared(client)
    checksum = receipt['raw_sha256'] if artifact == 'raw' else receipt['normalized_blob_sha256']
    (app.state.var_dir/'raw_inputs'/(checksum+'.bin')).write_bytes(b'corrupt synthetic test bytes')
    assert not assess(app, run, cutoff)['binding_checks_passed']


def test_source_binding_mismatch_not_just_matching_raw_bytes(client, app, monkeypatch):
    _, run, _, cutoff, _ = prepared(client)
    original = raw_inputs.raw_content
    def altered(*args):
        metadata, content = original(*args)
        metadata = copy.deepcopy(metadata); metadata['declaration']['license'] = 'wrong declaration'
        return metadata, content
    monkeypatch.setattr(raw_inputs, 'raw_content', altered)
    assert 'RAW_SOURCE_DECLARATION_MISMATCH' in assess(app, run, cutoff)['binding_errors']


def test_normalization_replay_detects_altered_available_at(client, app, monkeypatch):
    _, run, _, cutoff, _ = prepared(client)
    from apps.api import shadow_receipt_readiness as bridge
    original = bridge.raw_normalization.normalize_bytes
    def altered(*args):
        rows = original(*args); rows[0]['available_at'] = '2020-01-01T00:00:00+08:00'; return rows
    monkeypatch.setattr(bridge.raw_normalization, 'normalize_bytes', altered)
    assert 'RAW_NORMALIZATION_BINDING_MISMATCH' in assess(app, run, cutoff)['binding_errors']


def test_incomplete_and_published_runs_never_decode_rows(client, app, monkeypatch):
    source, rows = setup_source(client); run, content, _ = plan_run(client, source, [rows])
    assert 'UNPUBLISHED_INITIAL_RUN_REQUIRED' in assess(app, run, '2090-01-01T00:00:00Z')['binding_errors']
    accept_all(client, run, content)
    ok(post(client, f'/data/paged-runs/{run["id"]}/publish'))
    monkeypatch.setattr(raw_inputs, 'raw_content', lambda *a:pytest.fail('published rows must not be read'))
    assert 'UNPUBLISHED_INITIAL_RUN_REQUIRED' in assess(app, run, '2090-01-01T00:00:00Z')['binding_errors']


def test_concurrent_run_change_fails_final_recheck(client, app, monkeypatch):
    _, run, _, cutoff, _ = prepared(client)
    original = paging.get_run; calls = 0
    def changed(*args):
        nonlocal calls
        calls += 1
        value = original(*args)
        if calls > 1: value = {**value, 'processing_attempts':value['processing_attempts']+1}
        return value
    monkeypatch.setattr(paging, 'get_run', changed)
    assert 'INGESTION_CHANGED_DURING_INSPECTION' in assess(app, run, cutoff)['binding_errors']


def test_missing_schema_or_invalid_clock_fails_closed(client, app):
    _, run, _, cutoff, _ = prepared(client)
    assert not assess(app, run, '2026-11-05T16:00:00')['binding_checks_passed']
    with database(app.state.var_dir) as conn:
        conn.execute('DROP TRIGGER page_receipts_no_update')
    assert not assess(app, run, cutoff)['binding_checks_passed']


def test_store_snapshot_detects_committed_wal_and_raw_evidence_changes(tmp_path):
    import sqlite3
    path=tmp_path/'probe.sqlite'
    connection=sqlite3.connect(path)
    try:
        connection.execute('PRAGMA journal_mode=WAL')
        connection.execute('CREATE TABLE probe(value TEXT)');connection.commit()
        raw=tmp_path/'raw.bin';raw.write_bytes(b'original')
        before=store_hashes(tmp_path)
        connection.execute("INSERT INTO probe VALUES('new committed evidence')");connection.commit()
        assert (tmp_path/'probe.sqlite-wal').stat().st_size>0
        changed=store_hashes(tmp_path)
        assert changed['probe.sqlite']!=before['probe.sqlite']
        raw.write_bytes(b'changed')
        assert store_hashes(tmp_path)['raw.bin']!=changed['raw.bin']
    finally:connection.close()
