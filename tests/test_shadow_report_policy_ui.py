"""Small real API/React-handler journey; all files and prices are self-authored synthetic."""
import json
import select
import shutil
import subprocess
import sys
import time
from datetime import datetime, timedelta, timezone
from decimal import Decimal
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from apps.api import shadow_runtime
from apps.api.data import demo_payload
from apps.api.main import create_app
from apps.api.workbench_writer import RuntimeWriter
from tests.test_models import train_model
from tests.test_portfolio_research import ok, post
from tests.test_reference_data import reference_payload


@pytest.mark.skipif(sys.platform != 'linux', reason='Managed synthetic worker only; no native Windows claim')
@pytest.mark.parametrize('scenario', ['success', 'validation_retry', 'lost'])
def test_report_form_actual_model_versions_daily_results(tmp_path, monkeypatch, scenario):
    assert shutil.disk_usage(tmp_path).free > 1024**3
    clock = [datetime(2026, 10, 10, 8, tzinfo=timezone.utc)]
    monkeypatch.setattr(shadow_runtime, 'clock', lambda: clock[0])
    root = Path(__file__).resolve().parents[1]
    with RuntimeWriter(tmp_path / 'fresh-managed'):
      app = create_app(tmp_path / 'fresh-managed')
      with TestClient(app) as client:
        client.headers['Authorization'] = 'Bearer ' + app.state.tokens['owner']
        # Show that the ordinary demo alone cannot satisfy the reference binding.
        unbound = ok(client, '/datasets/demo', {})
        raw = demo_payload().model_dump(mode='json')
        for row in raw['rows']:
            # Explicit fictional bounds for this test, never exchange/broker facts.
            row['limit_up_price'] = str((Decimal(row['high']) * Decimal('1.2')).quantize(Decimal('.01')))
            row['limit_down_price'] = str((Decimal(row['low']) * Decimal('.8')).quantize(Decimal('.01')))
        ref = ok(client, '/data/reference-versions', reference_payload(raw))
        raw['reference_version_id'] = ref['id'];data = ok(client, '/datasets/import', raw)
        dates = sorted({r['date'] for r in raw['rows']})
        model = train_model(client, app, {'dataset_id': data['id'], 'factors': ['momentum'], 'lookback': 2, 'horizon': 1, 'candidate_alphas': [.1, 1.]}).json()
        assert model['status'] == 'COMPLETED'
        batch = ok(client, '/model-experiments/' + model['id'] + '/predict', {'dataset_id': data['id'], 'as_of': dates[65] + 'T23:59:59+08:00'})
        initial = {'token': app.state.tokens['owner'], 'model_id': model['id'], 'data': data, 'batch': batch,
                   'unbound_id': unbound['id'], 'days': dates[-2:], 'scenario': scenario, 'html': str(tmp_path/'ui-result.html')}
        calls=[];done=None;lost=False
        with (tmp_path/'bridge-stderr.log').open('x') as err:
          child=subprocess.Popen(['node','tests/shadowReportPolicyBridge.mjs'],cwd=root/'apps/web',stdin=subprocess.PIPE,stdout=subprocess.PIPE,stderr=err,text=True,bufsize=1)
          try:
            child.stdin.write(json.dumps(initial)+'\n');child.stdin.flush();deadline=time.monotonic()+60
            while child.poll() is None and time.monotonic()<deadline:
                if not select.select([child.stdout],[],[],1)[0]:continue
                line=child.stdout.readline()
                if not line:break
                value=json.loads(line)
                if value['op']=='done':done=value;break
                assert value['op']=='request' and value['url'].startswith('/api/v1/')
                assert value['headers']['Authorization']=='Bearer '+app.state.tokens['owner']
                if value['url']=='/api/v1/shadow-runs' and value['method']=='POST':clock[0]+=timedelta(seconds=1)
                response=client.request(value['method'],value['url'],content=value.get('body'),headers=value['headers'])
                calls.append({'method':value['method'],'path':value['url'],'body':json.loads(value['body']) if value.get('body') else None,'key':value['headers'].get('Idempotency-Key'),'status':response.status_code})
                reply={'seq':value['seq'],'status':response.status_code,'body':response.json()}
                if scenario=='lost' and not lost and value['url']=='/api/v1/report-policies' and value['method']=='POST' and response.status_code==201:
                    reply={'seq':value['seq'],'network_error':True};lost=True
                child.stdin.write(json.dumps(reply)+'\n');child.stdin.flush()
            child.wait(timeout=5)
          finally:
            if child.poll() is None:child.kill();child.wait(timeout=5)
            child.stdin.close();child.stdout.close()
        assert child.returncode==0,(tmp_path/'bridge-stderr.log').read_text()
        assert done
        policy_calls=[c for c in calls if c['path']=='/api/v1/report-policies' and c['method']=='POST']
        assert [c['status'] for c in policy_calls]==({'success':[201],'validation_retry':[422,201],'lost':[201,201]}[scenario])
        if scenario=='lost':assert policy_calls[0]['key']==policy_calls[1]['key'] and policy_calls[0]['body']==policy_calls[1]['body']
        records=client.get('/api/v1/shadow-runs',params={'strategy_version':done['strategy_id']}).json()['items']
        assert len(records)==2 and all(r['status']=='COMPLETED' and not r['valid_forward_observation'] for r in records)
        assert records[-1]['result']['canonical_ledger'][:len(records[0]['result']['canonical_ledger'])]==records[0]['result']['canonical_ledger']
        assert len(client.get('/api/v1/report-policies').json()['items'])==1
        (tmp_path/'journey.json').write_text(json.dumps({'scenario':scenario,'data':data['id'],'reference':ref['id'],'trained_model':model['id'],'prediction':batch['batch_id'],'calls':calls,'outcome':done,'browser_used':False,'windows_native':False},ensure_ascii=False,indent=2))
    assert shutil.disk_usage(tmp_path).free > 1024**3


def test_policy_strict_backend_permissions_and_disabled_periods(client,app):
    body={'enabled_periods':['DAILY'],'timezone':'Asia/Shanghai','week_boundary':'MONDAY','month_boundary':'CALENDAR_MONTH','valuation_cutoff':'16:00:00','benchmark_id':None,'fee_basis':'AFTER_COST','cashflow_method':'SEGMENTED_TWR','delivery_scope':'IN_APP'}
    for patch in ({'enabled_periods':['DAILY','DAILY']},{'valuation_cutoff':'24:00:00'},{'fee_basis':'BEFORE_FEES_DIAGNOSTIC'},{'benchmark_mode':'UNKNOWN'}):
        assert post(client,'/report-policies',{**body,**patch}).status_code==422
    for role in ('viewer','researcher'):
        headers={'Authorization':'Bearer '+app.state.tokens[role],'Idempotency-Key':'policy-role-'+role}
        assert client.post('/api/v1/report-policies',json=body,headers=headers).status_code==403
    assert client.post('/api/v1/report-policies',json=body,headers={'Authorization':'Bearer synthetic-invalid','Idempotency-Key':'policy-invalid'}).status_code==401
    value=ok(client,'/report-policies',{**body,'enabled_periods':[]})
    assert value['content']['enabled_periods']==[]
    assert len(client.get('/api/v1/report-policies').json()['items'])==1


def test_decision_equal_to_expiry_still_rejected_without_widening_coverage():
    from fastapi import HTTPException
    from tests.test_shadow_engine import fixture, step
    for seconds in ('00', '01'):
        frozen, rows = fixture()
        frozen['policy']['valid_until'] = f'2025-01-09T16:00:{seconds}+08:00'
        previous = None
        for day in ('2025-01-06', '2025-01-07', '2025-01-08'):
            previous = step(frozen, rows, day, previous)
        if seconds == '00':
            with pytest.raises(HTTPException, match='SHADOW_DECISION_OUTSIDE_REGISTERED_WINDOW'):
                step(frozen, rows, '2025-01-09', previous)
        else:
            result = step(frozen, rows, '2025-01-09', previous)
            assert result['effective_forward_days'] == 0
            assert result['canonical_ledger'][:len(previous['canonical_ledger'])] == previous['canonical_ledger']
