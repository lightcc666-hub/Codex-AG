"""Synthetic metadata -> actual local comparison -> TSX governance and human roles.

No DNS/HTTP provider traffic, downloaded papers/code, or trading permission.
The Node pipe uses FastAPI TestClient, not a browser or Windows runtime.
"""
import json
import os
from pathlib import Path
import selectors
import subprocess
import sys
import time
from dataclasses import replace

import pytest
from apps.api.comparison_research import _current
from tests import test_cont24_retrieval as retrieval
from tests.test_connectors import CONFIG, atom
from tests.test_library import version
from tests.test_library_governance import card_body, post, as_role
from tests.test_comparison_research import prepare_comparison, claim, complete

ROOT = Path(__file__).resolve().parents[1]


@pytest.mark.parametrize('scenario', ['before_send', 'after_commit'])
def test_offline_metadata_comparison_component_review(client, app, monkeypatch, tmp_path, scenario):
    monkeypatch.setattr(retrieval, 'CONFIG', replace(CONFIG, metadata_only=True))
    payload = atom().replace(b'Factor research', b'Self-authored synthetic method fixture')
    page = retrieval.published(client, app, monkeypatch, source='arxiv', payload=payload)
    assert page['result']['evidence_mode'] == 'SYNTHETIC_FIXTURE'
    imported = retrieval.select(client, page)
    assert imported.status_code == 200, imported.text
    identifier = imported.json()['items'][0]['item_id']
    detail = client.get('/api/v1/research-items/' + identifier).json()
    record = detail['source_records'][0]['connector_record']
    assert record['license'] == 'UNKNOWN' and record['rights']['download'] == 'UNKNOWN'
    assert record['source_record']['retrieved_at'] and record['source_record']['raw_sha256']
    # Separate, explicitly self-authored test text. Never relabel imported metadata rights.
    original = version(client, identifier, version='self-authored-offline-v1', license='SELF-AUTHORED',
        content='Self-authored synthetic fixture: measure costs; no claim of original paper reproduction.')
    assert not original['license_verified']
    segment = original['segments'][0]
    evidence = post(client, f'/research-items/{identifier}/evidence', {'version_id': original['id'],
        'anchor': segment['anchor'], 'quote': segment['original'], 'claim': 'Synthetic cost assumption', 'claim_type': 'AUTHOR_CLAIM'})
    assert evidence.status_code == 201, evidence.text
    manifest, _, _ = prepare_comparison(client, app)
    _, _, resolved = _current(app.state.var_dir, manifest['id'])
    as_role(client, app, 'researcher')
    card = post(client, f'/research-items/{identifier}/integration-cards', card_body(original, evidence.json(), resolved[-2]['id']))
    assert card.status_code == 201, card.text
    link = post(client, f'/research-items/{identifier}/experiment-links', {
        'integration_card_id': card.json()['id'], 'comparison_id': manifest['id'], 'track': 'A_SHARE_TRANSFER', 'expected_version': 0})
    assert link.status_code == 201, link.text
    assert link.json()['registration_timing'] == 'BEFORE_COMPARISON_RUN'
    job = claim(client, app, manifest)
    script = 'from apps.api.comparison_research import execute_comparison; import sys,json; print(json.dumps(execute_comparison(json.loads(sys.stdin.readline()),sys.argv[1])))'
    worker = subprocess.run([sys.executable, '-B', '-c', script, str(app.state.var_dir)],
        input=json.dumps(job['payload'])+'\n', capture_output=True, text=True, timeout=90,
        cwd=ROOT, env={**os.environ, 'ASHARE_VAR_DIR': str(app.state.var_dir), 'PYTHONDONTWRITEBYTECODE': '1'})
    (tmp_path/'comparison-worker.stderr').write_text(worker.stderr)
    assert worker.returncode == 0, worker.stderr
    result = json.loads(worker.stdout)
    assert len(result['arms']) == 5 and result['comparison']['decision'] == 'INCONCLUSIVE'
    published = complete(client, app, job, result)
    assert published.status_code == 200 and published.json()['status'] == 'SUCCEEDED', published.text
    as_role(client, app, 'researcher')
    process = subprocess.Popen(['node', 'tests/libraryGovernanceBridge.mjs'], cwd=ROOT/'apps/web',
        stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
    initial = {'researcher': app.state.tokens['researcher'], 'owner': app.state.tokens['owner'],
        'itemId': identifier, 'link': link.json(), 'scenario': scenario, 'html': str(tmp_path/'review.html')}
    process.stdin.write(json.dumps(initial)+'\n'); process.stdin.flush()
    selector = selectors.DefaultSelector(); selector.register(process.stdout, selectors.EVENT_READ)
    writes = []; summary = None; deadline = time.monotonic()+90
    try:
        while time.monotonic() < deadline:
            if not selector.select(timeout=1):
                if process.poll() is not None: break
                continue
            line = process.stdout.readline()
            if not line: break
            message = json.loads(line)
            if message.get('done'):
                summary = message; break
            is_request = message['method'] == 'POST' and message['url'].endswith('/adoptions')
            if is_request: writes.append(message)
            lose = is_request and len(writes) == 1
            if lose and scenario == 'before_send': response = None
            else: response = client.request(message['method'], message['url'], content=message.get('body'), headers=message['headers'])
            reply = {'seq': message['seq'], 'lost': True} if lose else {'seq': message['seq'], 'status': response.status_code, 'body': response.json()}
            process.stdin.write(json.dumps(reply)+'\n'); process.stdin.flush()
        process.wait(timeout=10)
    finally:
        selector.close()
        if process.poll() is None: process.kill(); process.wait(timeout=10)
        stderr = process.stderr.read(); (tmp_path/'component.stderr').write_text(stderr)
    assert process.returncode == 0 and summary, stderr
    assert len(writes) == 2
    assert writes[0]['headers'] == writes[1]['headers'] and writes[0]['body'] == writes[1]['body']
    # Store only nonsecret evidence; pipe messages carry ephemeral fixture tokens in memory.
    (tmp_path/'journey.json').write_text(json.dumps(summary, ensure_ascii=False, indent=2)+'\n')
    detail = client.get('/api/v1/research-items/'+identifier).json()
    assert detail['source_records'][0]['connector_record'] == record
    assert not list(app.state.var_dir.rglob('*.pdf'))
    assert not client.get('/api/v1/shadow-runs').json()['items']
