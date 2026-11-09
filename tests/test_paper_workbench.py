"""Real API + Chinese component on self-authored data; no provider/browser."""
from concurrent.futures import ThreadPoolExecutor
import json
import os
from pathlib import Path
import subprocess
from threading import Event

import pytest

from apps.api import paper_forward as paper, paper_virtual as virtual
from apps.api.core import database
from test_cont50_data_continuity import post, ok
from test_paper_virtual import setup, session, day_input, advance
from test_paper_license_review import set_clock, withdraw


def url(plan):
    return '/api/v1/paper-forward-plans/' + plan['id'] + '/workbench'


def view(client, plan):
    result = client.get(url(plan))
    assert result.status_code == 200, result.text
    return result.json()


def review_body(source):
    text = source['spec']['license_evidence']['text']
    return {'assertion': 'RECORD_FINDINGS_NOT_AUTHORIZATION',
        'expected_packet_sha256': source['license_evidence_receipt']['packet_sha256'],
        'requested_use': 'LOCAL_PAPER_DAILY', 'valid_from': '2025-01-06T18:00:00+08:00',
        'valid_until': '2025-01-09T18:00:00+08:00',
        'findings': [{'topic': t, 'assessment': 'SUPPORTS_REQUESTED_SCOPE',
                     'note': 'Self-authored test interpretation, not real permission.',
                     'anchor': {'start': 0, 'end': len(text), 'quote': text}}
                    for t in ['HOLDER', 'MARKET_READ', 'LOCAL_STORAGE', 'LOCAL_PAPER_USE', 'VALIDITY']]}


def test_actual_material_checks_review_rehearsal_two_days_and_chinese_component(client, app, monkeypatch, tmp_path):
    plan, source, bars = setup(client, monkeypatch)
    review = ok(post(client, '/paper-forward-plans/' + plan['id'] + '/license-reviews', review_body(source)))['record']
    rehearsal = ok(post(client, '/paper-forward-plans/' + plan['id'] + '/rehearsals', {
        'assertion': 'SELF_AUTHORED_SYNTHETIC_REHEARSAL_ONLY', 'signal_date': '2025-01-02', 'end_date': '2025-01-06'}))
    s = ok(session(client, plan)); previous = None
    for day in ['2025-01-07', '2025-01-08']:
        body = day_input(client, monkeypatch, source, bars, day)
        ok(post(client, '/paper-forward-plans/' + plan['id'] + '/daily-checks',
                {k: v for k, v in body.items() if k != 'expected_previous_id'}))
        body['expected_previous_id'] = previous
        previous = ok(advance(client, plan, s, body))['id']
    with database(app.state.var_dir) as c:
        before = paper.storage_usage(c)
    ready = view(client, plan)
    assert ready['preparation']['material_binding_status'] == 'MATCHED'
    assert ready['preparation']['status'] == 'BLOCKED' and ready['effective_forward_days'] == 0
    assert ready['license_reviews']['items'][0]['current']['document_state'] == 'READY_FOR_EXTERNAL_VERIFICATION'
    assert all(x['content']['material_checks'] == 'ENGINEERING_CHECKS_PASSED' for x in ready['daily_checks'])
    assert [r['id'] for r in ready['rehearsals']] == [rehearsal['id']]
    assert ready['simulations'][0]['day_count'] == 2
    last = ready['simulations'][0]['latest']['content']
    assert last['reconciliation'] == {'status': 'EXACT_CENTS_AND_SHARES', 'cash_cents': 0,
        'quantities': {'SH.600000': 500, 'SZ.000001': 500}, 'nav_cents': 1000000}
    assert [x['fee_cny'] for x in last['report']['fills']] == ['5.00', '5.00']
    assert not last['report']['timing_contract']['actual_execution_proven']
    with database(app.state.var_dir) as c:
        assert before == paper.storage_usage(c)  # GET stores no preparation/report.
    set_clock(monkeypatch, '2025-01-09T18:00:00+08:00')
    expired = view(client, plan)
    assert 'REVIEW_EXPIRED' in expired['license_reviews']['items'][0]['current']['issues']
    ok(withdraw(client, plan, review))
    withdrawn = view(client, plan)
    assert 'REVIEW_WITHDRAWN' in withdrawn['license_reviews']['items'][0]['current']['issues']
    ok(post(client, '/data/source-versions/' + source['id'] + '/withdraw', {'expected_event_id': None, 'reason': 'self-authored test withdrawal'}))
    source_withdrawn = view(client, plan)
    assert source_withdrawn['preparation']['material_binding_status'] == 'BLOCKED'
    assert 'SOURCE_WITHDRAWN' in source_withdrawn['license_reviews']['items'][0]['current']['issues']
    assert source_withdrawn['simulations'] == ready['simulations']  # Explicit history remains visible.
    fixture = tmp_path / 'actual-api-responses.json'
    fixture.write_text(json.dumps(dict(ready=ready, expired=expired, withdrawn=withdrawn, source_withdrawn=source_withdrawn), ensure_ascii=False))
    web = Path(__file__).resolve().parents[1] / 'apps/web'
    result = subprocess.run(['node', '--test', 'tests/paperWorkbench.test.mjs'], cwd=web,
        env={**os.environ, 'PAPER_WORKBENCH_FIXTURE': str(fixture), 'PAPER_WORKBENCH_CACHE': str(tmp_path / 'components')},
        text=True, capture_output=True, timeout=45)
    (tmp_path / 'component.log').write_text(result.stdout + result.stderr)
    assert result.returncode == 0, result.stdout + result.stderr
    assert 'actual API' in result.stdout


def test_empty_results_shared_read_roles_plan_scope_and_no_mutating_route(client, app, monkeypatch):
    plan, _, _ = setup(client, monkeypatch)
    other = ok(post(client, '/paper-forward-plans', {**plan['content']['spec'], 'name': 'Other self-authored plan'}))['plan']
    ok(session(client, plan))
    for role in ['owner', 'researcher', 'viewer']:
        client.headers['Authorization'] = 'Bearer ' + app.state.tokens[role]
        result = view(client, other)
        assert result['simulations'] == result['daily_checks'] == result['rehearsals'] == []
        assert result['license_reviews']['items'] == []
        assert result['read_only'] and not result['real_runtime_enabled'] and not result['live_enabled']
    assert client.get(url({'id': 'pp_plan_' + 'f'*24})).status_code == 404
    client.headers['Authorization'] = 'Bearer ' + app.state.tokens['owner']
    assert post(client, url(plan).removeprefix('/api/v1'), {'approve': True}).status_code == 405
    client.headers.pop('Authorization')
    assert client.get(url(plan), headers={'X-Role': 'owner'}).status_code == 401


@pytest.mark.parametrize('kind', ['preparation', 'virtual'])
def test_corrupt_stored_hash_never_becomes_empty_or_passed(client, app, monkeypatch, kind):
    plan, _, _ = setup(client, monkeypatch)
    s = ok(session(client, plan))
    table, identifier, schema = (
        ('paper_forward_preparations', plan['id'], paper.SCHEMA)
        if kind == 'preparation' else ('paper_virtual_records', s['id'], virtual.SCHEMA))
    # Only this test's new synthetic DB. Restore the trigger before querying;
    # the check must detect content corruption, not just missing schema.
    update_trigger = next(k for k in schema if 'no_update' in k)
    with database(app.state.var_dir) as c:
        c.execute('DROP TRIGGER ' + update_trigger)
        c.execute('UPDATE ' + table + ' SET sha256=? WHERE id=?', ('0'*64, identifier))
        c.execute(schema[update_trigger])
    response = client.get(url(plan))
    assert response.status_code == 409 and 'INTEGRITY' in response.text
    assert 'simulations' not in response.json().get('data', {})


def test_current_read_and_source_withdrawal_are_serialized(client, monkeypatch):
    plan, source, _ = setup(client, monkeypatch)
    entered, release, mutation_started = Event(), Event(), Event()
    original = paper.bound_materials
    def hold(var, p):
        material = original(var, p); entered.set()
        assert release.wait(4)
        return material
    def revoke():
        mutation_started.set()
        return post(client, '/data/source-versions/' + source['id'] + '/withdraw', {'expected_event_id': None, 'reason': 'concurrency fixture'})
    with ThreadPoolExecutor(max_workers=2) as pool:
        with monkeypatch.context() as m:
            m.setattr(paper, 'bound_materials', hold)
            reading = pool.submit(view, client, plan)
            assert entered.wait(4)
            mutation = pool.submit(revoke)
            assert mutation_started.wait(4)
            try:
                assert not mutation.done()
            finally:
                release.set()
            assert reading.result()['preparation']['material_binding_status'] == 'MATCHED'
            assert mutation.result().status_code == 200
    assert view(client, plan)['preparation']['material_binding_status'] == 'BLOCKED'


def test_bounded_summary_refuses_without_truncation(client, monkeypatch):
    plan, _, _ = setup(client, monkeypatch)
    monkeypatch.setattr(paper, 'MAX_RECORDS', 1)
    response = client.get(url(plan))
    assert response.status_code == 409 and 'PAPER_WORKBENCH_CAPACITY' in response.text
