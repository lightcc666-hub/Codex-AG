"""Bounded decoder process and retained failure evidence (synthetic only)."""
import base64
import hashlib
import io
import subprocess
import sys
import uuid

import pyarrow as pa
import pyarrow.parquet as pq
import pytest
from fastapi import HTTPException

from apps.api.raw_parquet import decode_parquet
from apps.api.data import demo_payload
from test_reference_data import reference_payload, send

pytestmark = pytest.mark.skipif(sys.platform != 'linux', reason='Linux hard-limit decoder')


def extension_original():
    # Inert metadata, not pickle bytecode or executable payload. The unknown
    # extension must be rejected even though its physical storage is a string.
    field = pa.field('symbol', pa.string(), metadata={
        b'ARROW:extension:name': b'cont50.inert_test_extension',
        b'ARROW:extension:metadata': b'inert-non-executable-fixture',
    })
    table = pa.Table.from_arrays([pa.array(['SH.600000'])], schema=pa.schema([field]))
    output = io.BytesIO()
    pq.write_table(table, output)
    return output.getvalue()


def test_actual_extension_metadata_rejected_without_filesystem_effect(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    before = tuple(tmp_path.iterdir())
    original = extension_original()
    with pytest.raises(HTTPException) as error:
        decode_parquet(original)
    assert error.value.status_code == 422
    assert error.value.detail['code'] == 'PARQUET_RESOURCE_OR_FORMAT_REJECTED'
    assert tuple(tmp_path.iterdir()) == before
    # The input byte object remains unchanged; no execution hooks registered.
    assert hashlib.sha256(original).digest() == hashlib.sha256(extension_original()).digest()


def test_failed_api_decode_retains_original_hash_and_attempt(client, app):
    fixture = demo_payload().model_dump(mode='json')
    reference = send(client, '/api/v1/data/reference-versions', reference_payload(fixture))
    original = extension_original()
    checksum = hashlib.sha256(original).hexdigest()
    raw = send(client, '/api/v1/data/raw-files', {
        'file_name': 'inert-extension.parquet', 'format': 'parquet',
        'content_base64': base64.b64encode(original).decode(),
        'source': 'synthetic fixture', 'license': 'synthetic software verification only',
        'synthetic': True,
    })
    datasets_before = client.get('/api/v1/datasets').json()
    response = client.post('/api/v1/data/normalization-runs', json={
        'raw_file_id': raw['id'], 'name': 'extension rejection evidence',
        'reference_version_id': reference['id'],
        'units': {'volume': 'shares', 'amount': 'CNY', 'price': 'CNY_PER_SHARE'},
    }, headers={'Idempotency-Key': str(uuid.uuid4())})
    assert response.status_code == 422, response.text
    assert response.json()['error']['code'] == 'PARQUET_RESOURCE_OR_FORMAT_REJECTED'
    retained = client.get('/api/v1/data/raw-files/' + raw['id'] + '/content')
    assert retained.status_code == 200
    assert retained.content == original
    assert retained.headers['X-Content-SHA256'] == checksum == raw['raw_sha256']
    assert (app.state.var_dir / 'raw_inputs' / (checksum + '.bin')).read_bytes() == original
    attempts = client.get('/api/v1/data/normalization-attempts').json()['items']
    matches = [attempt for attempt in attempts if attempt['raw_file_id'] == raw['id']]
    assert len(matches) == 1
    assert matches[0]['status'] == 'FAILED'
    assert matches[0]['finished_at'] is not None
    assert matches[0]['error_code'] == 'PARQUET_RESOURCE_OR_FORMAT_REJECTED'
    assert client.get('/api/v1/datasets').json() == datasets_before


def test_real_child_timeout_kills_and_reaps_process(monkeypatch):
    real_run = subprocess.run
    real_popen = subprocess.Popen
    children = []

    def tracked_popen(*args, **kwargs):
        child = real_popen(*args, **kwargs)
        children.append(child)
        return child

    def bounded_sleep(command, **kwargs):
        # Verify production contract, then substitute a harmless sleep helper
        # and short test-only timeout. Production decoder stays at 15 seconds.
        assert command[0] == sys.executable and command[1] == '-I'
        assert command[-1] == '--decode'
        assert kwargs['timeout'] == 15
        kwargs['timeout'] = 0.25
        return real_run([sys.executable, '-I', '-c', 'import time; time.sleep(30)'], **kwargs)

    monkeypatch.setattr(subprocess, 'Popen', tracked_popen)
    monkeypatch.setattr(subprocess, 'run', bounded_sleep)
    with pytest.raises(HTTPException) as error:
        decode_parquet(b'PAR1xxxxPAR1')
    assert error.value.detail['code'] == 'PARQUET_TIMEOUT'
    assert len(children) == 1
    # subprocess.run must kill AND wait on the actual child before returning.
    assert children[0].returncode == -9
    assert children[0].poll() == -9
