"""Run the composition against real local synthetic API ingestion and receipts."""
import copy
from datetime import timedelta, date
import pytest
from apps.api.synthetic_evidence_flow import run_synthetic_flow
from apps.api.shadow_action_readiness import version_sha256
from apps.api.data import aware
from test_shadow_receipt_readiness import prepared, store_hashes
from test_shadow_window_readiness import fixture as window_fixture
from test_shadow_action_readiness import fixture as action_fixture
from test_cont50_data_continuity import post, ok


def scenario(client):
    source, run, receipt, cutoff, _ = prepared(client)
    # Persisted original dates are historical. Never forge a forward reception.
    from apps.api.data import demo_payload
    symbol = demo_payload().rows[0].symbol
    days = sorted({r.date.isoformat() for r in demo_payload().rows if r.symbol == symbol})[:3]
    w = window_fixture(3)
    w['protocol']['exchanges'] = [symbol[:2]]
    w['protocol']['start_date'] = days[0]
    frozen = (aware(days[0]+'T00:00:00+08:00')-timedelta(days=1)).isoformat()
    w['protocol']['frozen_at'] = frozen
    w['calendar'].update(coverage_start=days[0], coverage_end=days[-1])
    # Explicit daily calendar including intervening closed days.
    start, end = date.fromisoformat(days[0]), date.fromisoformat(days[-1])
    w['calendar']['sessions'] = [{'exchange':ex,'date':(start+timedelta(days=i)).isoformat(),
        'is_open':(start+timedelta(days=i)).isoformat() in days,'available_at':frozen}
        for i in range((end-start).days+1) for ex in w['protocol']['exchanges']]
    for r, day in zip(w['records'], days):
        r['business_date'] = day
        for key, clock in [('received_at','15:00'),('recorded_at','15:01'),('decision_at','16:00'),('finalized_at','16:01')]:
            r[key] = day+'T'+clock+':00+08:00'
    a = action_fixture()
    a['symbols'] = [symbol.replace('.','')]
    row = a['versions'][0]
    row.update(symbol=a['symbols'][0], effective_date=days[0], available_at=frozen, received_at=frozen)
    return source, run, receipt, cutoff, symbol, a, w


def execute(app, s):
    _, run, _, cutoff, symbol, a, w = s
    r = run_synthetic_flow(app.state.var_dir, run['id'], symbols=[symbol], actions=a, window=w, as_of=cutoff)
    assert r['real_shadow_start'] == 'BLOCKED' and r['effective_real_observation_days'] == 0
    assert r['effective_day_increment'] == 0 and r['live_permission'] is False
    return r


def test_actual_ingestion_to_bound_symbols_actions_and_window(client, app, tmp_path):
    s = scenario(client); before = copy.deepcopy(s); files = store_hashes(app.state.var_dir)
    r = execute(app, s)
    assert r['flow_completed'], r['errors']
    assert len(r['daily_evidence']) == 3
    assert r['window']['hypothetical_qualifying_days'] == 0
    for day in r['daily_evidence']:
        assert day['errors'] == ['MARKET_EVIDENCE_AFTER_DECISION']
        mapped = day['market_bindings'][0]
        assert mapped['raw_symbol'] == s[4]
        assert mapped['derived_symbol'] == s[4].replace('.','')
        assert mapped['receipt_binding']['raw_sha256'] == s[2]['raw_sha256']
        assert day['action_selection']['selected_versions'][0]['revision'] == 1
    assert s == before and store_hashes(app.state.var_dir) == files
    import json
    (tmp_path/'flow-result.json').write_text(json.dumps(r, indent=2))


def test_action_revision_is_selected_at_each_decision_not_latest(client, app):
    s = scenario(client); a,w = s[-2:]
    prior = a['versions'][0]
    revision = {**prior, 'revision':2, 'previous_sha256':version_sha256(prior),
        'status':'CANCELLED', 'available_at':w['records'][1]['decision_at'],
        'received_at':w['records'][1]['decision_at']}
    a['versions'].append(revision)
    r = execute(app,s)
    assert r['flow_completed']
    assert [d['action_selection']['selected_versions'][0]['revision'] for d in r['daily_evidence']] == [1,2,2]


def test_action_chain_failure_invalidates_daily_data(client, app):
    s = scenario(client); s[-2]['versions'][0]['previous_sha256'] = 'f'*64
    r = execute(app,s)
    assert r['flow_completed']
    assert all('ACTION_DECLARATIONS_INVALID' in d['errors'] for d in r['daily_evidence'])
    assert r['window']['hypothetical_qualifying_days'] == 0


def test_revoked_license_source_fails_closed(client, app):
    s = scenario(client)
    ok(post(client, f'/data/source-versions/{s[0]["id"]}/withdraw', {'expected_event_id':None,'reason':'synthetic revoke'}))
    r = execute(app,s)
    assert not r['flow_completed'] and r['window'] is None


def test_unknown_license_fails_closed(client, app, monkeypatch):
    s = scenario(client)
    from apps.api import synthetic_evidence_flow as flow
    original = flow.paging.eligible
    def unknown(*args):
        source = copy.deepcopy(original(*args)); source['spec']['license'] = 'UNKNOWN'; return source
    monkeypatch.setattr(flow.paging,'eligible',unknown)
    assert 'SYNTHETIC_FIXTURE_LICENSE_REQUIRED' in execute(app,s)['errors']


def test_corrupt_retained_original_fails_closed(client, app):
    s = scenario(client)
    (app.state.var_dir/'raw_inputs'/(s[2]['raw_sha256']+'.bin')).write_bytes(b'corrupt')
    r = execute(app,s)
    assert not r['flow_completed'] and not r['daily_evidence']


@pytest.mark.parametrize('change',['missing','duplicate','real','wrong_symbol'])
def test_invalid_inputs_never_credit_observation(client, app, change):
    s = scenario(client)
    if change == 'missing': s[-1]['records'][0]['business_date'] = '1990-01-01'
    if change == 'duplicate': s[-1]['records'].append(copy.deepcopy(s[-1]['records'][0]))
    if change == 'real': s[-1]['records'][0]['synthetic'] = False
    if change == 'wrong_symbol': s[-2]['symbols'] = ['SZ000001']
    r = execute(app,s)
    assert r['window'] is None or r['window']['hypothetical_qualifying_days'] == 0


def test_current_review_binds_evidence_but_cannot_turn_backfill_into_forward(client, app):
    s = scenario(client)
    for row in s[-1]['records']:
        row.update(decision_at=s[3], recorded_at=s[3], finalized_at=s[3], mode='BACKFILL')
    r = execute(app,s)
    assert r['flow_completed']
    assert all(not d['errors'] and d['evidence_sha256'] for d in r['daily_evidence'])
    assert r['window']['hypothetical_qualifying_days'] == 0
    assert all('BACKFILL_OR_NON_FORWARD' in d['reasons'] for d in r['window']['daily_assessments'])


def test_future_decision_fails_without_exposing_future_action(client, app):
    s = scenario(client)
    s[-1]['records'][0]['decision_at'] = '2090-01-01T16:00:00+08:00'
    r = execute(app,s)
    assert r['errors'] == ['DECISION_AFTER_REVIEW_CUTOFF']
    assert not r['daily_evidence'] and r['window'] is None


def test_cli_reads_actual_store_in_fresh_process(client, app, tmp_path):
    import json, subprocess, sys
    from pathlib import Path
    s = scenario(client)
    packet = dict(run_id=s[1]['id'], symbols=[s[4]], actions=s[-2], window=s[-1], as_of=s[3])
    source, output = tmp_path/'request.json', tmp_path/'result.json'
    source.write_text(json.dumps(packet))
    cmd = [sys.executable, str(Path(__file__).resolve().parents[1]/'scripts/synthetic-evidence-flow.py'),
        '--var-dir',str(app.state.var_dir),'--input',str(source),'--output',str(output)]
    ran = subprocess.run(cmd, capture_output=True, text=True, timeout=30)
    assert ran.returncode == 0, ran.stdout+ran.stderr
    r = json.loads(output.read_text())
    assert r['flow_completed'] and len(r['daily_evidence']) == 3
    assert r['window']['hypothetical_qualifying_days'] == 0
    before = output.read_bytes()
    assert subprocess.run(cmd,capture_output=True,timeout=30).returncode == 2
    assert output.read_bytes() == before
    source.write_text('{"run_id":"a","run_id":"b"}')
    cmd[-1] = str(tmp_path/'bad.json')
    assert subprocess.run(cmd,capture_output=True,timeout=30).returncode == 2
    assert not (tmp_path/'bad.json').exists()


def test_universe_market_requires_its_calendar(client, app):
    s = scenario(client)
    s[-1]['protocol']['exchanges'] = ['SZ']
    s[-1]['calendar']['sessions'] = [row for row in s[-1]['calendar']['sessions'] if row['exchange'] == 'SZ']
    r = execute(app,s)
    assert r['errors'] == ['UNIVERSE_EXCHANGE_CALENDAR_MISMATCH']
    assert r['window'] is None and not r['daily_evidence']


def test_extra_calendar_market_cannot_expand_session_days(client, app):
    s = scenario(client)
    s[-1]['protocol']['exchanges'] = ['SH','SZ']
    r = execute(app,s)
    assert r['errors'] == ['UNIVERSE_EXCHANGE_CALENDAR_MISMATCH']
    assert r['window'] is None
