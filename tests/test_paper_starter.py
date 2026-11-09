"""The normal application endpoints, only project-generated synthetic material."""
from concurrent.futures import ThreadPoolExecutor
import json
import os
from pathlib import Path
import subprocess
import select
import time
import uuid

import pytest

from apps.api import paper_forward as paper
from apps.api.core import database
from test_cont50_data_continuity import post, ok

CONFIG = {'name': '我的两证券合成演练', 'initial_cash': '10010.00', 'cash_buffer': '0',
          'max_participation': '1', 'slippage_bps': '0'}
ROOT = '/paper-synthetic-starter'


def preview(client, config=None):
    return ok(post(client, ROOT + '/preview', config or CONFIG))


def confirmation(p):
    return {**p['config'], 'expected_preview_sha256': p['preview_sha256'], 'confirm_synthetic': True}


def counts(var):
    with database(var) as c:
        return {name: c.execute('SELECT COUNT(*) FROM ' + name).fetchone()[0]
                for name in ['page_sources', 'page_runs', 'page_receipts', 'page_attempts', 'paper_forward_preparations', 'paper_virtual_records']}


def test_preview_register_separate_rehearsal_real_receipts_and_duplicate(client, app):
    before = counts(app.state.var_dir)
    p = preview(client)
    assert counts(app.state.var_dir) == before
    assert p['summary']['row_count'] == 6 and p['synthetic'] and p['effective_forward_days'] == 0
    assert p['rules']['provenance'] == 'SYNTHETIC_ASSUMPTION'
    key = str(uuid.uuid4()); body = confirmation(p)
    registered = ok(post(client, ROOT + '/register', body, key))
    plan = registered['plan']; path = '/paper-forward-plans/' + plan['id']
    state = client.get('/api/v1' + path + '/workbench').json()
    assert state['rehearsals'] == [] and state['simulations'] == []
    assert registered['check']['content']['status'] == 'BLOCKED'
    assert state['preparation']['warmup']['first_received_at'][:10] > '2025-01-06'
    prior = counts(app.state.var_dir)
    assert ok(post(client, ROOT + '/register', body, key)) == registered
    assert ok(post(client, ROOT + '/register', body))['already_registered'] is True
    assert counts(app.state.var_dir) == prior
    run_key = str(uuid.uuid4())
    report = ok(post(client, path + '/rehearsals', registered['rehearsal_request'], run_key))
    assert ok(post(client, path + '/rehearsals', registered['rehearsal_request'], run_key)) == report
    content = report['content']
    assert content['status'] == 'COMPLETED_SYNTHETIC_REHEARSAL'
    assert content['effective_forward_days'] == 0 and content['broker_calls'] == 0
    assert all(fill['date'] > registered['rehearsal_request']['signal_date'] for fill in content['report']['fills'])
    # Hand check of the fixed self-authored prices, not an investment claim:
    # 10010 - 500*10.14 - 200*24.11 - 10 fees = 108 cash;
    # final 500*10.27 + 200*24.21 + 108 = 10085 estimated NAV.
    assert content['report']['nav'][-1]['cash_cny'] == '108.00'
    assert content['report']['metrics']['final_nav_cny'] == '10085.00'
    assert content['report']['metrics']['total_fees_cny'] == '10.00'
    assert client.get('/api/v1/accounts').json()['items'] == []
    assert client.get('/api/v1/shadow-accounts').json()['items'] == []
    assert counts(app.state.var_dir)['paper_virtual_records'] == 0
    assert len(client.get('/api/v1' + path + '/workbench').json()['rehearsals']) == 1
    assert client.get('/api/v1' + ROOT + '/status').json()['items'][0]['plan']['id'] == plan['id']


def test_concurrent_registration_one_material_set_and_one_plan(client, app):
    body = confirmation(preview(client))
    with ThreadPoolExecutor(max_workers=2) as pool:
        results = list(pool.map(lambda _: ok(post(client, ROOT + '/register', body)), range(2)))
    assert results[0]['starter']['id'] == results[1]['starter']['id']
    assert sum(r['already_registered'] for r in results) == 1
    assert counts(app.state.var_dir) == {'page_sources': 1, 'page_runs': 1, 'page_receipts': 1,
        'page_attempts': 1, 'paper_forward_preparations': 3, 'paper_virtual_records': 0}


def test_final_transaction_fault_preserves_dependencies_and_unknown_request(client, app, monkeypatch):
    body = confirmation(preview(client)); original = paper.store; key = str(uuid.uuid4())
    def fault(c, kind, content):
        if kind == 'STARTER': raise RuntimeError('self-authored failure after plan/check')
        return original(c, kind, content)
    with monkeypatch.context() as m:
        m.setattr(paper, 'store', fault)
        assert post(client, ROOT + '/register', body, key).status_code == 500
    partial = counts(app.state.var_dir)
    assert partial['page_sources'] == partial['page_runs'] == partial['page_receipts'] == 1
    assert partial['paper_forward_preparations'] == 0
    assert client.get('/api/v1' + ROOT + '/status').json()['items'] == []
    blocked = post(client, ROOT + '/register', body, key)
    assert blocked.status_code == 409 and 'REQUEST_OUTCOME_UNKNOWN' in blocked.text
    # An explicit test operator has inspected the known injected fault above.
    # The UI cannot silently replace an uncertain request with this new key.
    result = ok(post(client, ROOT + '/register', body))
    after = counts(app.state.var_dir)
    assert result['plan']['id'] and after['paper_forward_preparations'] == 3
    assert all(after[k] == partial[k] for k in partial if k not in ['paper_forward_preparations'])


def test_withdrawal_blocks_reuse_and_changed_config_cannot_create_a_new_source(client, app):
    registered = ok(post(client, ROOT + '/register', confirmation(preview(client))))
    source_id = registered['plan']['content']['spec']['source_version_id']
    withdrawn = ok(post(client, '/data/source-versions/' + source_id + '/withdraw', {'expected_event_id': None, 'reason': 'synthetic example withdrawal'}))
    before = counts(app.state.var_dir)
    assert post(client, ROOT + '/register', confirmation(preview(client))).status_code == 409
    changed = preview(client, {**CONFIG, 'name': '不同名字不绕过撤回'})
    response = post(client, ROOT + '/register', confirmation(changed))
    assert response.status_code == 409 and 'PAPER_STARTER_SOURCE_CHANGED' in response.text
    assert counts(app.state.var_dir) == before
    ok(post(client, '/data/source-versions/' + source_id + '/restore', {'expected_event_id': withdrawn['id'], 'reason': 'synthetic restore cannot revive starter'}))
    assert post(client, ROOT + '/register', confirmation(preview(client))).status_code == 409
    assert 'PAPER_STARTER_SOURCE_CHANGED' in post(client, ROOT + '/register', confirmation(changed)).text
    assert counts(app.state.var_dir) == before


def test_preview_tampering_permissions_and_capacity_refuse_without_materials(client, app, monkeypatch):
    p = preview(client); body = confirmation(p); before = counts(app.state.var_dir)
    for changes in [{'initial_cash': '10020.00'}, {'expected_preview_sha256': '0'*64}, {'confirm_synthetic': False},
                    {'synthetic': False}, {'source_version_id': 'pretend-real'}, {'received_at': '2025-01-02T00:00:00Z'}]:
        assert post(client, ROOT + '/register', {**body, **changes}).status_code in [409, 422]
    for role in ['viewer', 'researcher']:
        client.headers['Authorization'] = 'Bearer ' + app.state.tokens[role]
        assert client.get('/api/v1' + ROOT + '/status').status_code == 200
        assert post(client, ROOT + '/preview', CONFIG).status_code == 403
        assert post(client, ROOT + '/register', body).status_code == 403
    client.headers['Authorization'] = 'Bearer ' + app.state.tokens['owner']
    monkeypatch.setattr(paper, 'MAX_RECORDS', 2)
    response = post(client, ROOT + '/register', body)
    assert response.status_code == 409 and 'PAPER_PREPARATION_CAPACITY' in response.text
    assert counts(app.state.var_dir) == before


def test_stop_allows_preview_and_read_but_no_registration_or_rehearsal(client, app):
    p = preview(client); registered = ok(post(client, ROOT + '/register', confirmation(p)))
    ok(post(client, '/runtime-controls/stop', {'reason': '停止合成演练测试'}))
    before = counts(app.state.var_dir)
    status = client.get('/api/v1' + ROOT + '/status').json()
    assert status['stopped'] and status['items'][0]['plan']['id'] == registered['plan']['id']
    assert preview(client)['synthetic']
    assert post(client, ROOT + '/register', confirmation(p)).status_code == 409
    response = post(client, '/paper-forward-plans/' + registered['plan']['id'] + '/rehearsals', registered['rehearsal_request'])
    assert response.status_code == 409
    assert counts(app.state.var_dir) == before


@pytest.mark.parametrize('changes', [{'initial_cash': 'NaN'}, {'initial_cash': '1000000.01'}, {'initial_cash': '0'},
                                   {'cash_buffer': 'NaN'}, {'max_participation': '2'}, {'slippage_bps': '-1'}])
def test_invalid_inputs_safe_errors(client, app, changes):
    before = counts(app.state.var_dir)
    response = post(client, ROOT + '/preview', {**CONFIG, **changes})
    assert response.status_code == 422
    assert '/workspace/' not in response.text and 'Traceback' not in response.text
    assert counts(app.state.var_dir) == before


@pytest.mark.parametrize('scenario', ['normal', 'register_lost'])
def test_actual_react_handlers_to_application_api_and_report(client, app, tmp_path, scenario):
    web = Path(__file__).resolve().parents[1] / 'apps/web'
    responses = {}; requests = []; registrations = []; dropped = False; done = None
    env = {**os.environ, 'PAPER_STARTER_CACHE': str(tmp_path / 'bridge-cache')}
    with (tmp_path / 'bridge-errors.log').open('x') as errors:
        child = subprocess.Popen(['node', 'tests/paperStarterBridge.mjs'], cwd=web, env=env,
            stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=errors, text=True, bufsize=1)
        try:
            child.stdin.write(json.dumps({'token': app.state.tokens['owner'], 'scenario': scenario}) + '\n')
            child.stdin.flush(); deadline = time.monotonic() + 45
            while time.monotonic() < deadline:
                if not select.select([child.stdout], [], [], .5)[0]:
                    if child.poll() is not None: break
                    continue
                line = child.stdout.readline()
                if not line: break
                request = json.loads(line)
                if request.get('done'):
                    done = request; break
                path = request['url']; method = request['method']
                if not path.startswith('/api/v1/') or method not in ['GET', 'POST']:
                    raise AssertionError('Unexpected bridge route or method')
                headers = request['headers']
                if headers.get('Authorization') != 'Bearer ' + app.state.tokens['owner']:
                    raise AssertionError('Unexpected test identity; no request forwarded')
                response = client.request(method, path, content=request.get('body'), headers=headers)
                value = response.json(); requests.append({'path': path, 'method': method, 'status': response.status_code})
                if method == 'POST' and path.endswith('/register'):
                    registrations.append((headers.get('Idempotency-Key'), request.get('body'), value))
                    responses['registered'] = value
                if method == 'POST' and path.endswith('/preview'): responses['preview'] = value
                if method == 'POST' and path.endswith('/rehearsals'): responses['result'] = value
                if method == 'GET' and path.endswith('/workbench'): responses['workbench'] = value
                if path.endswith('/status'): responses['status'] = value
                lose = scenario == 'register_lost' and not dropped and method == 'POST' and path.endswith('/register') and response.status_code == 201
                if lose: dropped = True
                child.stdin.write(json.dumps({'seq': request['seq'], 'status': response.status_code, 'body': value, 'drop': lose}) + '\n')
                child.stdin.flush()
            assert done is not None, 'Bridge did not finish; inspect isolated stderr log'
            child.wait(timeout=5)
            assert child.returncode == 0, (tmp_path / 'bridge-errors.log').read_text()
        finally:
            if child.poll() is None:
                child.terminate()
                try: child.wait(timeout=3)
                except subprocess.TimeoutExpired: child.kill(); child.wait(timeout=3)
            child.stdin.close(); child.stdout.close()
    (tmp_path / 'request-summary.json').write_text(json.dumps(requests, indent=2))  # No headers, keys or tokens.
    assert all(r['status'] in [200, 201] for r in requests)
    assert len(registrations) == (2 if scenario == 'register_lost' else 1)
    if dropped:
        assert registrations[0] == registrations[1]  # Same identity-bound key/body/result.
    registered = responses['registered']; plan_id = registered['plan']['id']
    workbench = client.get('/api/v1/paper-forward-plans/' + plan_id + '/workbench').json()
    responses['workbench'] = workbench
    assert len(workbench['rehearsals']) == 1 and workbench['effective_forward_days'] == 0
    assert workbench['simulations'] == [] and workbench['broker_calls'] == 0
    assert counts(app.state.var_dir)['paper_forward_preparations'] == 4
    assert counts(app.state.var_dir)['page_receipts'] == 1
    assert client.get('/api/v1/accounts').json()['items'] == []
    if scenario == 'normal':
        fixture = tmp_path / 'actual-api-responses.json'
        fixture.write_text(json.dumps(responses, ensure_ascii=False))
        test = subprocess.run(['node', '--test', 'tests/paperStarter.test.mjs'], cwd=web,
            env={**os.environ, 'PAPER_STARTER_CACHE': str(tmp_path / 'components'), 'PAPER_STARTER_FIXTURE': str(fixture)},
            capture_output=True, text=True, timeout=45)
        (tmp_path / 'components.log').write_text(test.stdout + test.stderr)
        assert test.returncode == 0, test.stdout + test.stderr
        assert 'actual API' in test.stdout
