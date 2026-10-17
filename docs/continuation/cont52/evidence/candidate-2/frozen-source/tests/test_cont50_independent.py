"""Non-author adversarial cases; synthetic data, real coordinated child processes."""
import copy
import json
import os
import time
import select
import subprocess
import sys
from decimal import Decimal

import pytest
from fastapi import HTTPException
from apps.api import data_continuity as paging
from apps.api import data, raw_inputs, reference_data
from apps.api.core import digest
from test_reference_data import reference_payload, send
from test_cont50_data_continuity import setup_source, plan_run, accept_all, page_body, post, ok


def test_independent_transport_key_cannot_change_body_or_domain(client):
    source, rows = setup_source(client)
    body = dict(source['spec'])
    for key in ('reference_sha256', 'converter_version'):
        body.pop(key, None)
    body['source_id'] = 'independent-key-source'
    first = ok(post(client, '/data/source-versions', body, key='shared-domain-key'))
    changed = {**body, 'source_id': 'another-source'}
    assert post(client, '/data/source-versions', changed, key='shared-domain-key').status_code == 409
    run, _, spec = plan_run(client, source, [rows])
    assert post(client, '/data/paged-runs', spec, key='shared-domain-key').status_code == 409
    state = client.get('/api/v1/data/paged-runs/' + run['id']).json()
    control = {'expected_state': state['status'], 'expected_sha256': state['run_sha256'], 'reason': 'explicit cancellation'}
    cancelled = ok(post(client, '/data/paged-runs/' + run['id'] + '/cancel', control, key='control-key'))
    assert post(client, '/data/paged-runs/' + run['id'] + '/resume', control, key='control-key').status_code == 409
    assert post(client, '/data/paged-runs/' + run['id'] + '/cancel', {**control, 'reason': 'changed'}, key='control-key').status_code == 409
    assert ok(post(client, '/data/paged-runs/' + run['id'] + '/cancel', control, key='control-key'))['id'] == cancelled['id']
    assert first['spec']['source_id'] == body['source_id']


def test_independent_historical_control_receipt_after_restore(client):
    source, _ = setup_source(client)
    path = '/data/source-versions/' + source['id']
    body = {'expected_event_id': None, 'reason': 'initial withdrawal'}
    withdrawn = ok(post(client, path + '/withdraw', body, key='withdraw-original'))
    restored = ok(post(client, path + '/restore', {'expected_event_id': withdrawn['id'], 'reason': 'explicit restoration'}))
    replay = ok(post(client, path + '/withdraw', body, key='withdraw-original'))
    assert replay['id'] == withdrawn['id']
    current = client.get('/api/v1' + path).json()['governance']
    assert current['state'] == 'ACTIVE' and current['event_id'] == restored['id']


def test_independent_lineage_rehash_does_not_replace_fixed_intent(client, app):
    source, rows = setup_source(client)
    run, contents, _ = plan_run(client, source, [rows])
    accept_all(client, run, contents)
    published = ok(post(client, '/data/paged-runs/' + run['id'] + '/publish'))
    original = data.get_dataset_manifest(app.state.var_dir, published['dataset_id'])
    for field in ('source_sha256', 'reference_sha256', 'converter_sha256'):
        forged = copy.deepcopy(original)
        lineage = forged['paged_ingestion_lineage']
        lineage[field] = '0' * 64
        lineage['publish_identity'] = digest({k: v for k, v in lineage.items() if k != 'publish_identity'})
        forged['manifest']['paged_ingestion_lineage'] = copy.deepcopy(lineage)
        with pytest.raises(HTTPException) as error:
            paging.verify_dataset_lineage(app.state.var_dir, forged)
        assert error.value.detail['code'] == 'PAGE_INTEGRITY'


CHILD = r'''
import sys,json
from types import SimpleNamespace
from fastapi import HTTPException
from apps.api import data_continuity as p
from apps.api.core import account_coordinator
item=json.loads(sys.stdin.readline())
request=SimpleNamespace(app=SimpleNamespace(state=SimpleNamespace(var_dir=item['var'])),state=SimpleNamespace(actor='owner'))
def pause():
 print('HELD',flush=True)
 assert sys.stdin.readline().strip()=='release'
def fault(stage):
 if stage==item.get('pause_stage'):pause()
p._fault=fault
print('ATTEMPTING',flush=True)
try:
 if item['action']=='withdraw':
  with account_coordinator(item['var']):
   result=p.withdraw_source(item['source'],p.SourceEvent(expected_event_id=None,reason='ordered child withdrawal'),request)
   if item.get('pause_withdraw'):pause()
 elif item['action']=='page':
  result=p.accept_page(item['run'],0,p.PageInput.model_validate(item['body']),request)
 else:result=p.publish_run(item['run'],request)
 print(json.dumps({'ok':True,'result':result}),flush=True)
except HTTPException as exc:print(json.dumps({'ok':False,'status':exc.status_code,'detail':exc.detail}),flush=True)
'''


def launch(app, **item):
    process = subprocess.Popen([sys.executable, '-c', CHILD], stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, bufsize=1)
    process.stdin.write(json.dumps({'var': str(app.state.var_dir), **item}) + '\n')
    process.stdin.flush()
    assert child_line(process) == 'ATTEMPTING'
    return process


def child_line(process):
    deadline = time.monotonic() + 20
    value = bytearray()
    while True:
        remaining = deadline - time.monotonic()
        assert remaining > 0 and select.select([process.stdout], [], [], remaining)[0], 'child handshake timed out'
        part = os.read(process.stdout.fileno(), 1)
        assert part, 'child exited before handshake'
        if part == b'\n':
            return value.decode()
        value.extend(part)


def held(process):
    assert child_line(process) == 'HELD'


def finish(process, release=False):
    output, error = process.communicate('release\n' if release else '', timeout=30)
    assert process.returncode == 0, error
    return json.loads(output.strip().splitlines()[-1])


def close_children(*children):
    for process in children:
        if process is not None and process.poll() is None:
            process.kill()
            process.communicate(timeout=5)


def test_independent_two_process_publish_single_identity(client, app):
    source, rows = setup_source(client)
    run, contents, _ = plan_run(client, source, [rows])
    accept_all(client, run, contents)
    first = second = None
    try:
        first = launch(app, action='publish', run=run['id'], pause_stage='before_publication_commit')
        held(first)
        second = launch(app, action='publish', run=run['id'])
        assert not select.select([second.stdout], [], [], 0.2)[0], 'second publisher bypassed coordination'
        a = finish(first, release=True)
        b = finish(second)
        assert a['ok'] and b['ok'], (a, b)
        assert a['result']['dataset_id'] == b['result']['dataset_id']
        assert a['result']['publication_ref'] == b['result']['publication_ref']
        assert len([r for r in paging.records(app.state.var_dir, 'page_publication_receipts') if r['run_id'] == run['id']]) == 1
    finally:
        close_children(first, second)


@pytest.mark.parametrize('withdraw_first', [True, False])
def test_independent_process_withdraw_page_commit_order(client, app, withdraw_first):
    source, rows = setup_source(client)
    run, contents, _ = plan_run(client, source, [rows])
    page = dict(action='page', run=run['id'], body=page_body(contents[0], 0))
    withdraw = dict(action='withdraw', source=source['id'])
    first = second = None
    try:
        first = launch(app, **({**withdraw, 'pause_withdraw': True} if withdraw_first else {**page, 'pause_stage': 'after_page_commit'}))
        held(first)
        second = launch(app, **(page if withdraw_first else withdraw))
        assert not select.select([second.stdout], [], [], 0.2)[0], 'contender bypassed admission lock'
        a, b = finish(first, release=True), finish(second)
        assert a['ok'], a
        if withdraw_first:
            assert not b['ok'] and b['status'] == 409
            assert paging.receipt(app.state.var_dir, run['id'], 0, optional=True) is None
        else:
            assert b['ok'], b
            assert paging.receipt(app.state.var_dir, run['id'], 0)['run_id'] == run['id']
        assert paging.source_state(app.state.var_dir, source['id'])[1]['state'] == 'REVOKED'
    finally:
        close_children(first, second)


def test_independent_two_security_pit_golden(client, app, monkeypatch):
    # Clock injection only controls server receipt facts; no client ingested_at.
    stamp = ['2026-10-11T09:00:00+00:00']
    for module in (paging, raw_inputs, reference_data):
        monkeypatch.setattr(module, 'now', lambda: stamp[0])
    rows = []
    for day, a, b in ((12, '10', '20'), (13, '11', '18'), (14, '12.1', '19.8')):
        for symbol, price in (('SH.600000', a), ('SZ.000001', b)):
            rows.append({'symbol': symbol, 'date': f'2026-10-{day}', 'open': price, 'high': price, 'low': price, 'close': price, 'volume': 1000, 'amount': str(Decimal(price)*1000), 'available_at': f'2026-10-{day}T08:00:00+00:00'})
    ref = send(client, '/api/v1/data/reference-versions', reference_payload({'rows': rows}))
    source = ok(post(client, '/data/source-versions', {'source_id': 'independent-golden', 'version': '1', 'mode': 'SYNTHETIC_PAGED', 'source': 'independent-synthetic', 'license': 'self-authored', 'synthetic': True, 'reference_version_id': ref['id'], 'units': {'volume': 'shares', 'amount': 'CNY', 'price': 'CNY_PER_SHARE'}, 'expires_at': '2099-01-01T00:00:00Z'}))
    run, contents, _ = plan_run(client, source, [rows[:2], rows[2:4], rows[4:]], scope_id='two-symbols')
    for index, content in enumerate(contents):
        stamp[0] = f'2026-10-{12+index}T09:00:00+00:00'
        ok(post(client, f'/data/paged-runs/{run["id"]}/pages/{index}', page_body(content, index)))
    old = ok(post(client, '/data/paged-runs/' + run['id'] + '/publish'))
    revised = {**rows[2], 'revision': 2, 'available_at': '2026-10-15T08:00:00+00:00', 'open': '10', 'high': '10', 'low': '10', 'close': '10', 'amount': '10000'}
    stamp[0] = '2026-10-16T08:00:00+00:00'
    correction, content, _ = plan_run(client, source, [[revised]], scope_id='two-symbols', run_kind='CORRECTION', parent_dataset_id=old['dataset_id'])
    accept_all(client, correction, content)
    new = ok(post(client, '/data/paged-runs/' + correction['id'] + '/publish'))
    for cutoff, historical_count, replay_count, hprice, rprice in (
        ('2026-10-13T08:30:00+00:00', 4, 2, '11', None),
        ('2026-10-14T12:00:00+00:00', 6, 6, '11', '11'),
        ('2026-10-15T12:00:00+00:00', 6, 6, '10', '11'),
        ('2026-10-16T09:00:00+00:00', 6, 6, '10', '10')):
        for mode, count, price in (('historical', historical_count, hprice), ('replay', replay_count, rprice)):
            selected = data.load_rows(app.state.var_dir, new['dataset_id'], as_of=cutoff, knowledge_mode=mode)
            assert len(selected) == count
            chosen = [r for r in selected if r['symbol']=='SH.600000' and r['date']=='2026-10-13']
            assert ([Decimal(r['close']) for r in chosen] == [] if price is None else [Decimal(r['close']) for r in chosen] == [Decimal(price)])
    assert len(data.load_rows(app.state.var_dir, old['dataset_id'], include_revisions=True)) == 6
    assert len(data.load_rows(app.state.var_dir, new['dataset_id'], include_revisions=True)) == 7
    assert old['coverage'] == new['coverage'] and new['correction_seq'] == 1


def test_independent_source_withdrawal_blocks_new_snapshot_use_not_history(client, app):
    source, rows = setup_source(client)
    run, contents, _ = plan_run(client, source, [rows])
    accept_all(client, run, contents)
    published = ok(post(client, '/data/paged-runs/' + run['id'] + '/publish'))
    ok(post(client, '/data/source-versions/' + source['id'] + '/withdraw', {'expected_event_id': None, 'reason': 'deny future use'}))
    with pytest.raises(HTTPException):
        data.load_rows(app.state.var_dir, published['dataset_id'])
    historical = data.load_rows(app.state.var_dir, published['dataset_id'], allow_withdrawn=True)
    assert len(historical) == len(rows)
    replay = ok(post(client, '/data/paged-runs/' + run['id'] + '/publish'))
    assert replay['dataset_id'] == published['dataset_id']
