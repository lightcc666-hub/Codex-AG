"""Real API/component writes with synthetic transport and injected loss; no network."""
from dataclasses import replace
import json
from pathlib import Path
import selectors
import subprocess
import time

import pytest
from tests import test_cont24_retrieval as retrieval
from tests.test_connectors import CONFIG
from tests.test_library_governance import as_role

ROOT = Path(__file__).resolve().parents[1]


@pytest.mark.parametrize('scenario', ['before_send', 'after_commit'])
def test_retrieval_and_lineage_actual_api_retry(client, app, monkeypatch, tmp_path, scenario):
    monkeypatch.setattr(retrieval, 'CONFIG', replace(CONFIG, metadata_only=True))
    page = retrieval.published(client, app, monkeypatch, source='github', max_results=1,
        payload={'total_count': 2, 'incomplete_results': False, 'items': [{'id': 901, 'full_name': 'synthetic/panel-one', 'description': 'Self-authored test metadata', 'default_branch': 'main'}]})
    other = retrieval.published(client, app, monkeypatch, source='github',
        payload={'total_count': 1, 'incomplete_results': False, 'items': [{'id': 902, 'full_name': 'synthetic/panel-two', 'default_branch': 'main'}]})
    assert page['result']['next_cursor'] and page['result']['evidence_mode'] == 'SYNTHETIC_FIXTURE'
    as_role(client, app, 'researcher')
    process = subprocess.Popen(['node', 'tests/libraryPanelBridge.mjs'], cwd=ROOT/'apps/web',
        stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
    initial = {'researcher': app.state.tokens['researcher'], 'owner': app.state.tokens['owner'],
        'page': page['search_id'], 'other_page': other['search_id'], 'record': page['items'][0]['record_id'],
        'html': str(tmp_path/'panels.html'), 'scenario': scenario}
    process.stdin.write(json.dumps(initial)+'\n'); process.stdin.flush()
    selector = selectors.DefaultSelector(); selector.register(process.stdout, selectors.EVENT_READ)
    writes = {}; summary = None; deadline = time.monotonic()+90
    try:
        while time.monotonic() < deadline:
            if not selector.select(timeout=1):
                if process.poll() is not None: break
                continue
            line = process.stdout.readline()
            if not line: break
            message = json.loads(line)
            if message.get('done'): summary = message; break
            lose = False
            if message.get('fault'):
                entries = writes.setdefault(message['url'], []); entries.append(message); lose = len(entries) == 1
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
    assert len(writes) == 5
    for path, entries in writes.items():
        assert len(entries) == 2, path
        assert entries[0]['headers'] == entries[1]['headers'] and entries[0]['body'] == entries[1]['body'], path
    (tmp_path/'journey.json').write_text(json.dumps(summary, ensure_ascii=False, indent=2)+'\n')
    # Query and continuation are queued but never executed against real providers.
    jobs = client.get('/api/v1/jobs').json()['items']
    assert len(jobs) == 4 and sum(job['status'] == 'QUEUED' for job in jobs) == 2
    assert not list(app.state.var_dir.rglob('*.pdf'))
    assert not client.get('/api/v1/shadow-runs').json()['items']
