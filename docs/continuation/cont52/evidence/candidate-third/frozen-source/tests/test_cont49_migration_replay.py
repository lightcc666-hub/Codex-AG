"""Root-authored integration and preservation checks, independent of flow author."""
from copy import deepcopy
import json
import sqlite3
import pytest
from fastapi import HTTPException
from apps.api.core import digest
from apps.api.ledger_lifecycle_replay import verify_lifecycle_bundle
from apps.api import ledger_cash_flow_schema as schema
from scripts import application_releases as controller
from test_cont47_migration import old_database, facts, MIGRATION as OLD_MIGRATION
from test_cont48_schema import migration as v2_migration
from test_cont49_cash_flows import account, body, flow


def migration(v):
    return {'registered_id':'ledger-cash-flows-v1','database':'ledger_shadow.sqlite',
            'from_version':v,'to_version':3,'reversible':True}


@pytest.mark.parametrize('version',[0,1,2])
def test_registered_upgrade_preserves_old_facts_and_repeats(tmp_path,version):
    path=old_database(tmp_path)
    if version==1:controller._migration({'manifest':{'migrations':[OLD_MIGRATION]}},tmp_path,{})
    if version==2:controller._migration({'manifest':{'migrations':[v2_migration(0)]}},tmp_path,{})
    before=facts(path)
    package={'manifest':{'migrations':[migration(version)]}}
    controller._migration(package,tmp_path,{})
    assert facts(path)==before
    with sqlite3.connect(path) as c:
        assert c.execute('PRAGMA user_version').fetchone()==(3,)
        assert schema.validate_schema(c)=={'validated':True,'schema_version':3}
    controller._migration(package,tmp_path,{})
    assert facts(path)==before


def test_migration_exception_rolls_back_all_new_schema(tmp_path,monkeypatch):
    path=old_database(tmp_path);before=facts(path);original=schema.apply_schema
    def injected(c):
        original(c)
        raise RuntimeError('after schema before version')
    monkeypatch.setattr(schema,'apply_schema',injected)
    with pytest.raises(RuntimeError):
        controller._migration({'manifest':{'migrations':[migration(0)]}},tmp_path,{})
    assert facts(path)==before
    with sqlite3.connect(path) as c:
        assert c.execute('PRAGMA user_version').fetchone()==(0,)
        assert c.execute("SELECT name FROM sqlite_master WHERE name='ledger_cash_flow_sources'").fetchall()==[]


def bundle(client,aid):
    r=client.get('/api/v1/accounts/'+aid+'/lifecycle/bundle')
    assert r.status_code==200,r.text
    return r.json()['snapshot']


def test_legacy_v1_still_verifies_and_cannot_carry_flows(client,account):
    old=bundle(client,account)
    old['schema_version']='ledger-lifecycle-v1'
    old.pop('cash_flow_sources');old.pop('cash_flow_commands')
    assert verify_lifecycle_bundle(old,digest(old))['status']=='VERIFIED_HISTORICAL_ACCOUNTING'
    assert flow(client,account,body(client,account)).status_code==200
    changed=bundle(client,account);changed['schema_version']='ledger-lifecycle-v1'
    changed.pop('cash_flow_sources');changed.pop('cash_flow_commands')
    with pytest.raises(HTTPException):verify_lifecycle_bundle(changed,digest(changed))


@pytest.mark.parametrize('tamper',['sources','receipt','projection'])
def test_rehash_does_not_authorize_inconsistent_flow_evidence(client,account,tamper):
    assert flow(client,account,body(client,account)).status_code==200
    snap=deepcopy(bundle(client,account))
    if tamper=='sources':snap['cash_flow_sources']=[]
    elif tamper=='receipt':
        row=snap['cash_flow_commands'][0];value=json.loads(row['response_json'])
        value['cash_before_cny']='0.00';row['response_json']=json.dumps(value)
    else:snap['account']['cash']='2000.00'
    with pytest.raises(HTTPException):verify_lifecycle_bundle(snap,digest(snap))


def test_event_receipt_failure_rolls_back_money_and_source(client,app,account,monkeypatch):
    from apps.api import ledger_lifecycle as lc
    original=lc._finish
    def injected(*args,**kw):
        value=original(*args,**kw)
        raise RuntimeError('receipt write injected loss')
    request=body(client,account)
    with monkeypatch.context() as patch:
        patch.setattr(lc,'_finish',injected)
        # Error middleware deliberately converts unexpected failures to a
        # redacted uncertain-outcome HTTP response; verify durable facts below.
        response=flow(client,account,request)
        assert response.status_code==500
    with sqlite3.connect(app.state.var_dir/'ledger_shadow.sqlite') as c:
        assert c.execute('SELECT cash FROM accounts WHERE id=?',(account,)).fetchone()==(100000,)
        assert c.execute('SELECT count(*) FROM ledger_cash_flow_sources').fetchone()==(0,)
        assert c.execute("SELECT count(*) FROM ledger_events WHERE event_type='DEPOSIT'").fetchone()==(0,)
    assert flow(client,account,request).status_code==200
    assert verify_lifecycle_bundle(bundle(client,account),digest(bundle(client,account)))['account']['cash']=='1050.00'


@pytest.mark.parametrize('tamper',['protocol','cash_bool','zero_bool','source_spaces'])
def test_independent_rehash_attacks_do_not_bypass_flow_contract(client,account,tamper):
    assert flow(client,account,body(client,account,amount_cny='0.01')).status_code==200
    snap=deepcopy(bundle(client,account));event=snap['ledger_events'][-1]
    details=json.loads(event['details'])
    if tamper=='protocol':
        snap['protocol']['synthetic']=False
        snap['account']['protocol']=deepcopy(snap['protocol'])
        details['protocol_sha256']=digest(snap['protocol'])
    elif tamper=='cash_bool':event['cash_delta']=True
    elif tamper=='zero_bool':event['quantity_delta']=False
    else:
        details['command']['source_key']=' source-1 '
        snap['cash_flow_sources'][0]['source_key']=' source-1 '
    request_sha=digest({'operation':'CASH_FLOW','body':details['command']})
    snap['cash_flow_sources'][0]['request_sha256']=request_sha
    snap['cash_flow_commands'][0]['request_sha256']=request_sha
    canonical={k:v for k,v in event.items() if k not in ('sequence','event_hash')}
    canonical['details']=details
    event['details']=json.dumps(details);event['event_hash']=digest(canonical)
    snap['event_head_sha256']=snap['account']['event_head_sha256']=event['event_hash']
    receipt=json.loads(snap['cash_flow_commands'][0]['response_json'])
    receipt['event_head_sha256']=event['event_hash']
    receipt['source_key']=details['command']['source_key']
    snap['cash_flow_commands'][0]['response_json']=json.dumps(receipt)
    with pytest.raises(HTTPException):verify_lifecycle_bundle(snap,digest(snap))


def test_competing_withdrawals_keep_one_cash_projection(client,account):
    from concurrent.futures import ThreadPoolExecutor
    first=body(client,account,direction='WITHDRAWAL',amount_cny='600.00')
    second=dict(first,business_key='flow-2',source_key='source-2')
    with ThreadPoolExecutor(max_workers=2) as pool:
        responses=list(pool.map(lambda value:flow(client,account,value),[first,second]))
    assert sorted(r.status_code for r in responses)==[200,409]
    snap=bundle(client,account)
    assert snap['account']['cash']=='400.00' and len(snap['cash_flow_sources'])==1
