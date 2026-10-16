"""Reference-bound research integration using clearly synthetic, owned fixtures."""
from datetime import date, timedelta
import json
import os
import subprocess
import sys
import uuid

import pytest
from apps.api.data import demo_payload, load_rows, get_dataset_manifest
from apps.api.reference_data import get_reference
from apps.api.platform import create_backup, restore_backup
from apps.api.models import feature_rows, ModelExperiment
from test_integration import running_system


def send(client, path, body):
    response = client.post(path, json=body, headers={'Idempotency-Key': str(uuid.uuid4())})
    assert response.status_code < 300, response.text
    return response.json()


def reference_payload(data):
    start, end = min(r['date'] for r in data['rows']), max(r['date'] for r in data['rows'])
    current, last = date.fromisoformat(start), date.fromisoformat(end)
    days = []
    while current <= last:
        for exchange in ('SH', 'SZ'):
            days.append({'date': current.isoformat(), 'exchange': exchange, 'is_open': current.weekday() < 5,
                         'available_at': '2024-01-01T00:00:00+08:00', 'reason': '合成工作日日历，非真实交易所数据'})
        current += timedelta(days=1)
    instruments = []
    for symbol in sorted({r['symbol'] for r in data['rows']}):
        exchange, local_code = symbol.split('.')
        base = {'effective_from': '2000-01-01', 'available_at': '2000-01-01T00:00:00+08:00'}
        instruments.append({'instrument_id': 'ins_' + exchange + '_' + local_code, 'exchange': exchange,
                            'local_code': local_code, 'listed_at': '2000-01-01',
                            'name_history': [{**base, 'name': '合成证券' + local_code}],
                            'status_history': [{**base, 'status': 'TRADING'}]})
    return {'name': '合成主数据日历', 'source': 'generated-reference-fixture', 'source_version': 'v1',
            'source_document': 'fixture://generated/cont02', 'license': 'owned synthetic fixture',
            'synthetic': True, 'provenance': 'synthetic_fixture', 'coverage_start': start, 'coverage_end': end,
            'instruments': instruments, 'calendar': days}


def test_bound_snapshot_real_worker_report_and_restore(running_system, tmp_path):
    app, client, port = running_system
    data = demo_payload().model_dump(mode='json')
    ref = send(client, '/data/reference-versions', reference_payload(data))
    data['reference_version_id'] = ref['id']
    snapshot = send(client, '/datasets/import', data)
    assert snapshot['manifest']['calendar_version'] == ref['calendar_version']
    assert snapshot['reference_provenance']['provider_verified'] is False
    assert send(client, '/datasets/import', data)['duplicate'] is True
    experiment = send(client, '/experiments', {'name': '绑定日历真实worker', 'dataset_id': snapshot['id']})
    job = send(client, '/experiments/' + experiment['id'] + '/runs', {})
    env = os.environ.copy()
    env.update(ASHARE_VAR_DIR=str(app.state.var_dir), ASHARE_WORKER_TOKEN=app.state.tokens['research_worker'],
               ASHARE_API_URL=f'http://127.0.0.1:{port}')
    worker = subprocess.run([sys.executable, '-m', 'services.worker.main', '--once'], env=env,
                            capture_output=True, text=True, timeout=40)
    assert worker.returncode == 0, worker.stderr
    assert client.get('/jobs/' + job['id']).json()['status'] == 'SUCCEEDED'
    report = client.get('/experiments/' + experiment['id'] + '/report').json()
    assert report['manifest']['reference_version_id'] == ref['id']
    assert report['manifest']['calendar'] == ref['calendar_version']
    assert report['synthetic'] and report['research_conclusion'] == 'INCONCLUSIVE'
    # Actual business DB backup restores the pinned reference and immutable dataset together.
    backup = send(client, '/backups', {})
    restored = tmp_path / 'restored'
    restore_backup(app.state.var_dir / 'backups' / backup['id'], restored)
    assert get_reference(restored, ref['id'])['content_sha256'] == ref['content_sha256']
    assert get_dataset_manifest(restored, snapshot['id']) == get_dataset_manifest(app.state.var_dir, snapshot['id'])
    rows = load_rows(restored, snapshot['id'])
    assert len(rows) == 240 and {row['instrument_id'] for row in rows} == {'ins_SH_600000', 'ins_SH_600036', 'ins_SZ_000001'}
    features, *_ = feature_rows(rows, ModelExperiment(name='绑定ID', dataset_id=snapshot['id']))
    assert features and all(item['instrument_id'].startswith('ins_') for item in features)


def test_reference_access_control_and_duplicate_identity(client, app):
    data = demo_payload().model_dump(mode='json')
    body = reference_payload(data)
    ref = send(client, '/api/v1/data/reference-versions', body)
    # Reordered input has identical logical contents.
    body['calendar'].reverse(); body['instruments'].reverse()
    again = send(client, '/api/v1/data/reference-versions', body)
    assert again['id'] == ref['id'] and again['duplicate']
    for role in ('viewer', 'library_worker', 'research_worker', 'evaluator'):
        response = client.post('/api/v1/data/reference-versions', json=body,
                               headers={'Authorization':'Bearer '+app.state.tokens[role], 'Idempotency-Key':str(uuid.uuid4())})
        assert response.status_code == 403
    assert len(client.get('/api/v1/data/reference-versions').json()['items']) == 1


def test_non_synthetic_importer_declaration_never_becomes_provider_verified(client):
    data = demo_payload().model_dump(mode='json')
    body = reference_payload(data)
    # This tests declaration handling only, not authentic market input.
    body.update(synthetic=False, provenance='manual_declaration', source='manual declaration test')
    ref = send(client, '/api/v1/data/reference-versions', body)
    assert ref['provider_verified'] is False and ref['pit_provenance'] == 'IMPORTER_ASSERTED'
    data.update(synthetic=False, reference_version_id=ref['id'])
    snapshot = send(client, '/api/v1/datasets/import', data)
    assert not snapshot['reference_provenance']['provider_verified']
    assert 'REFERENCE_IMPORTER_ASSERTED' in {w['code'] for w in snapshot['quality_report']['warnings']}
