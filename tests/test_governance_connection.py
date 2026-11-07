"""Fresh synthetic SQLite facts: connection reuse must never reuse authority."""
import json
import sqlite3
import subprocess
import sys
from contextlib import closing

import pytest
from fastapi import HTTPException

from apps.api import data_continuity as paging, data_withdrawals as withdrawals
from apps.api.core import digest
from apps.api.workbench_writer import RuntimeWriter


def seed(root):
    root.mkdir(exist_ok=True)
    assert not (root / 'business.sqlite').exists()
    spec = {'source_id': 'self-authored-test', 'expires_at': '2099-01-01T00:00:00Z'}
    identifier = 'srcv_' + digest(spec)[:24]
    with closing(sqlite3.connect(root / 'business.sqlite')) as c, c:
        paging.create_schema(c)
        c.execute('CREATE TABLE datasets(id TEXT PRIMARY KEY,metadata TEXT NOT NULL)')
        c.execute('CREATE TABLE dataset_withdrawals(payload TEXT,sha256 TEXT,dataset_id TEXT)')
        paging.put(c, 'page_sources', {'id': identifier, 'spec': spec})
        for name, parent in [('parent', None), ('child', 'parent')]:
            meta = {'parent_dataset_id': parent, 'paged_ingestion_lineage': {'source_version_id': identifier}}
            c.execute('INSERT INTO datasets VALUES(?,?)', (name, json.dumps(meta)))
    return identifier


def revoke(root, source):
    with closing(sqlite3.connect(root / 'business.sqlite')) as c, c:
        paging.put(c, 'page_source_events', {'id': 'test-event', 'source_version_id': source,
            'previous_event_id': None, 'state': 'REVOKED'})


def test_connection_is_readonly_autocommit_observes_new_commits_and_closes(tmp_path):
    source = seed(tmp_path)
    with withdrawals._governance_connection(tmp_path) as c:
        assert c.isolation_level is None and not c.in_transaction
        assert paging._source_state(c, source)[1]['state'] == 'ACTIVE'
        with pytest.raises(sqlite3.OperationalError, match='readonly'):
            c.execute('DELETE FROM datasets')
        revoke(tmp_path, source)
        assert paging._source_state(c, source)[1]['state'] == 'REVOKED'
        assert not c.in_transaction
    with pytest.raises(sqlite3.ProgrammingError, match='closed'):
        c.execute('SELECT 1')


@pytest.mark.parametrize('change', ['revoke', 'expire'])
def test_each_ancestor_rechecks_source_and_time_within_same_call(tmp_path, monkeypatch, change):
    source = seed(tmp_path)
    original = paging._source_state
    connections = []
    monkeypatch.setattr(paging, 'now', lambda: '2098-01-01T00:00:00Z')
    def checked(c, identifier):
        value = original(c, identifier)
        connections.append(c)
        if len(connections) == 1:
            if change == 'revoke':
                revoke(tmp_path, source)
            else:
                monkeypatch.setattr(paging, 'now', lambda: '2099-01-01T00:00:00Z')
        return value
    monkeypatch.setattr(paging, '_source_state', checked)
    with pytest.raises(HTTPException) as caught:
        withdrawals.assert_dataset_active(tmp_path, 'child')
    assert caught.value.detail['code'] == 'SOURCE_UNAVAILABLE'
    assert len(connections) == 2 and connections[0] is connections[1]
    with pytest.raises(sqlite3.ProgrammingError, match='closed'):
        connections[0].execute('SELECT 1')


def test_next_call_rereads_parent_withdrawal(tmp_path):
    seed(tmp_path)
    withdrawals.assert_dataset_active(tmp_path, 'child')
    event = {'id': 'self-authored-withdrawal', 'dataset_id': 'parent', 'previous_event_id': None, 'state': 'REVOKED'}
    with closing(sqlite3.connect(tmp_path / 'business.sqlite')) as c, c:
        c.execute('INSERT INTO dataset_withdrawals VALUES(?,?,?)', (json.dumps(event), digest(event), 'parent'))
    with pytest.raises(HTTPException) as caught:
        withdrawals.assert_dataset_active(tmp_path, 'child')
    assert caught.value.detail['code'] == 'DATASET_REVOKED'


@pytest.mark.parametrize('fault', ['source_digest', 'source_identity', 'event_digest', 'event_chain', 'unrelated_event_digest'])
def test_every_record_digest_identity_and_event_chain_still_checked(tmp_path, fault):
    source = seed(tmp_path)
    withdrawals.assert_dataset_active(tmp_path, 'child')
    with closing(sqlite3.connect(tmp_path / 'business.sqlite')) as c, c:
        if fault.startswith('source_'):
            c.execute('DROP TRIGGER page_sources_no_update')
            value = {'id': source, 'spec': {'source_id': 'tampered', 'expires_at': '2099-01-01T00:00:00Z'}}
            c.execute('UPDATE page_sources SET metadata=?,sha256=?', (json.dumps(value),
                'bad' if fault == 'source_digest' else digest(value)))
        else:
            value = {'id': 'test-event', 'source_version_id': 'different-source' if fault.startswith('unrelated') else source,
                'previous_event_id': 'missing' if fault == 'event_chain' else None, 'state': 'REVOKED'}
            c.execute('INSERT INTO page_source_events VALUES(?,?,?)', (value['id'], json.dumps(value),
                digest(value) if fault == 'event_chain' else 'bad'))
    with pytest.raises(HTTPException) as caught:
        withdrawals.assert_dataset_active(tmp_path, 'child')
    assert caught.value.detail['code'] == 'PAGE_INTEGRITY'


@pytest.mark.parametrize('fault', ['file', 'directory', 'symlink'])
def test_replaced_storage_refuses_success_without_reconnecting(tmp_path, fault):
    root = tmp_path / 'new-synthetic-runtime'
    seed(root)
    with pytest.raises(HTTPException) as caught:
        with withdrawals._governance_connection(root) as c:
            assert c.execute('SELECT count(*) FROM datasets').fetchone()[0] == 2
            if fault == 'directory':
                root.rename(tmp_path / 'retained-original-synthetic-runtime')
                seed(root)
            else:
                (root / 'business.sqlite').rename(root / 'retained-original-synthetic.sqlite')
                if fault == 'symlink':
                    (root / 'business.sqlite').symlink_to(root / 'retained-original-synthetic.sqlite')
                else:
                    with closing(sqlite3.connect(root / 'business.sqlite')) as replacement:
                        replacement.execute('CREATE TABLE replacement(value)')
    assert caught.value.detail['code'] == 'GOVERNANCE_STORAGE_CHANGED'
    with pytest.raises(sqlite3.ProgrammingError, match='closed'):
        c.execute('SELECT 1')


def test_managed_nonowner_process_keeps_existing_read_permission_without_write(tmp_path):
    root = tmp_path / 'managed-reader'
    with RuntimeWriter(root):
        source = seed(root)
        script = """
import sys
from apps.api.data_continuity import source_state
from apps.api.core import database
from apps.api.workbench_writer import WriterUnavailable
assert source_state(sys.argv[1], sys.argv[2])[1]['state'] == 'ACTIVE'
try:
    with database(sys.argv[1]):
        raise AssertionError('Non-owner must not gain write admission')
except WriterUnavailable as exc:
    assert str(exc) == 'WORKBENCH_OWNER_REQUIRED'
print('READ_ONLY_NONOWNER_OK')
"""
        result = subprocess.run([sys.executable, '-c', script, str(root), source],
                                text=True, capture_output=True, timeout=15)
        assert result.returncode == 0, result.stdout + result.stderr
        assert result.stdout.strip() == 'READ_ONLY_NONOWNER_OK'


def test_managed_api_experiment_runs_in_independent_readonly_worker_handler(tmp_path):
    from fastapi.testclient import TestClient
    from apps.api.main import create_app
    from test_cont50_data_continuity import ok, post
    root = tmp_path / 'managed-actual-research'
    with RuntimeWriter(root):
        app = create_app(root)
        with TestClient(app) as client:
            client.headers['Authorization'] = 'Bearer ' + app.state.tokens['owner']
            data = ok(post(client, '/datasets/demo'))
            experiment = ok(post(client, '/experiments', {'name': 'synthetic readonly worker',
                'dataset_id': data['id'], 'strategy': 'equal_weight'}))
            script = """
import sys,json
from apps.api.quant import execute_backtest
from apps.api.core import database
from apps.api.workbench_writer import WriterUnavailable
value=execute_backtest({'experiment_id':sys.argv[2]},sys.argv[1])
assert value['status']=='COMPLETED' and value['synthetic'] is True
try:
    with database(sys.argv[1]):
        raise AssertionError('Worker must not gain direct write access')
except WriterUnavailable as exc:
    assert str(exc)=='WORKBENCH_OWNER_REQUIRED'
print(json.dumps({'status':value['status'],'synthetic':value['synthetic'],'result_hash':value['result_hash']}))
"""
            result = subprocess.run([sys.executable, '-c', script, str(root), experiment['id']],
                                    text=True, capture_output=True, timeout=30)
            assert result.returncode == 0, result.stdout + result.stderr
            assert json.loads(result.stdout)['status'] == 'COMPLETED'
