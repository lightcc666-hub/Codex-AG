"""Independent v4 preservation and real-process cash persistence checks.

Auth fixtures are synthetic. Children invoke the domain with explicit owner
context; these are not broker, Windows or full controller transition tests.
"""
import json
import os
from pathlib import Path
import sqlite3
import subprocess
import sys

import pytest
from fastapi.testclient import TestClient
from apps.api.core import database
from apps.api.main import create_app
from apps.api.platform import create_backup, restore_backup
from apps.api import ledger_period_schema as schema
from apps.api.ledger_lifecycle_replay import build_lifecycle_bundle, verify_lifecycle_bundle
from scripts import application_releases as controller
from test_cont47_migration import old_database
from test_cont48_schema import migration as binding_migration
from test_cont49_migration_replay import migration as cash_migration
from test_cont49_cash_flows import account, body, flow
from test_ledger_lifecycle import DAYS
from test_portfolio_research import ok


def migration(version):
    return {'registered_id':'ledger-period-reports-v1','database':'ledger_shadow.sqlite',
            'from_version':version,'to_version':4,'reversible':True}


def retained(path):
    with sqlite3.connect(path) as c:
        tables=[r[0] for r in c.execute("SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%'")]
        return {name:sorted(c.execute('SELECT * FROM "'+name+'"').fetchall(),key=repr) for name in tables}


def prepare_old(tmp_path,version):
    path=old_database(tmp_path)
    controller._migration({'manifest':{'migrations':[binding_migration(0)]}},tmp_path,{})
    if version==3:
        controller._migration({'manifest':{'migrations':[cash_migration(2)]}},tmp_path,{})
    return path


@pytest.mark.parametrize('version',[2,3])
def test_v4_registered_migration_keeps_all_existing_rows(tmp_path,version):
    path=prepare_old(tmp_path,version);before=retained(path)
    package={'manifest':{'migrations':[migration(version)]}}
    controller._migration(package,tmp_path,{})
    after=retained(path)
    assert all(after[name]==rows for name,rows in before.items())
    with sqlite3.connect(path) as c:
        assert c.execute('PRAGMA user_version').fetchone()==(4,)
        assert schema.validate_schema(c)['schema_version']==4
    controller._migration(package,tmp_path,{})
    assert retained(path)==after


@pytest.mark.parametrize('version',[2,3])
def test_v4_schema_failure_rolls_back_source_version_and_every_table(tmp_path,monkeypatch,version):
    path=prepare_old(tmp_path,version);before=retained(path)
    with sqlite3.connect(path) as c:
        old_schema=c.execute('SELECT type,name,sql FROM sqlite_master ORDER BY type,name').fetchall()
    original=schema.apply_schema
    def fail_after_schema(c):
        original(c)
        raise RuntimeError('independent after v4 DDL before publication')
    monkeypatch.setattr(schema,'apply_schema',fail_after_schema)
    with pytest.raises(RuntimeError,match='independent after v4'):
        controller._migration({'manifest':{'migrations':[migration(version)]}},tmp_path,{})
    assert retained(path)==before
    with sqlite3.connect(path) as c:
        assert c.execute('PRAGMA user_version').fetchone()==(version,)
        assert c.execute('SELECT type,name,sql FROM sqlite_master ORDER BY type,name').fetchall()==old_schema


def test_consistent_backup_keeps_all_policies_receipts_stop_and_cash(client,app,account,tmp_path):
    aid=account;request=body(client,aid)
    committed=flow(client,aid,request);assert committed.status_code==200,committed.text
    policies=[]
    for number,enabled in enumerate([['DAILY','WEEKLY','MONTHLY'],['DAILY']]):
        policy=ok(client,f'/accounts/{aid}/period-report-policies',{
            'business_key':f'policy-backup-{number}',
            'expected_head_sha256':client.get(f'/api/v1/accounts/{aid}/lifecycle').json()['event_head_sha256'],
            'expected_policy_id':policies[-1]['id'] if policies else None,
            'enabled_periods':enabled,'approximation_policy':'NONE',
            'effective_after_session':DAYS[0],'source_evidence_sha256':'b'*64,'synthetic':True})
        policies.append(policy)
    ok(client,'/runtime-controls/stop',{'reason':'independent v4 retained stop'})
    before=retained(app.state.var_dir/'ledger_shadow.sqlite')
    backup=create_backup(app.state.var_dir);destination=tmp_path/'separate-v4-restore'
    manifest=restore_backup(app.state.var_dir/'backups'/backup['id'],destination)
    assert manifest['credentials_included'] is False
    assert retained(destination/'ledger_shadow.sqlite')==before
    recovered_app=create_app(destination)
    with TestClient(recovered_app) as recovered:
        recovered.headers['Authorization']='Bearer '+recovered_app.state.tokens['owner']
        assert recovered.get('/api/v1/runtime-controls').json()['stopped'] is True
        observed=recovered.get(f'/api/v1/accounts/{aid}/period-report-policies').json()
        assert observed['items']==policies and observed['current_policy_id']==policies[-1]['id']
        assert flow(recovered,aid,request).json()==committed.json()
        denied=flow(recovered,aid,body(recovered,aid,business_key='new-after-restore',source_key='new-after-restore'))
        assert denied.status_code==409 and 'RUNTIME_STOPPED' in denied.text
        with database(destination,'ledger_shadow.sqlite') as c:
            assert c.execute('PRAGMA user_version').fetchone()[0]==4
            schema.validate_schema(c)
            bundle=build_lifecycle_bundle(c,aid)
            assert verify_lifecycle_bundle(bundle['snapshot'],bundle['expected_sha256'])['account']['cash']=='1050.00'
    # Rejected request may append audit attempts only; immutable money/source/policy facts remain.
    after=retained(destination/'ledger_shadow.sqlite')
    for table in ('accounts','ledger_events','ledger_cash_flow_sources','ledger_lifecycle_requests',
                  'ledger_period_policies','ledger_period_policy_commands'):
        assert after[table]==before[table]
    assert retained(app.state.var_dir/'ledger_shadow.sqlite')==before


CHILD = r'''
import json,os,sys
from pathlib import Path
from types import SimpleNamespace
from apps.api import ledger_cash_flows as flows,ledger_lifecycle as lc,platform
value=json.loads(Path(sys.argv[2]).read_text())
request=SimpleNamespace(app=SimpleNamespace(state=SimpleNamespace(var_dir=Path(sys.argv[1]))),
                        state=SimpleNamespace(actor='owner',role='owner'))
action=sys.argv[3]
if action=='stop':
    platform.stop(platform.Reason(reason='independent process durable stop'),request)
    os._exit(93)
if action=='before_commit':
    def lost(*args,**kwargs):os._exit(91)
    lc._finish=lost
flows.cash_flow(value['account_id'],value['body'],request)
os._exit(92)
'''


@pytest.mark.skipif(os.name!='posix',reason='POSIX process-loss evidence; Windows separately unverified')
@pytest.mark.parametrize('boundary',['before_commit','after_commit'])
def test_real_process_cash_loss_retry_once_and_durable_stop(client,app,account,tmp_path,boundary):
    request=body(client,account);payload=tmp_path/'cash-child.json'
    payload.write_text(json.dumps({'account_id':account,'body':request}));logs=[]
    def child(action,expected):
        result=subprocess.run([sys.executable,'-c',CHILD,str(app.state.var_dir),str(payload),action],
                              capture_output=True,text=True,timeout=30,
                              env=dict(os.environ,PYTHONDONTWRITEBYTECODE='1'))
        logs.append({'action':action,'exit':result.returncode,'stdout':result.stdout,'stderr':result.stderr})
        (tmp_path/'cash-process-evidence.json').write_text(json.dumps(logs,indent=2))
        assert result.returncode==expected,result.stderr
    child(boundary,91 if boundary=='before_commit' else 92)
    with database(app.state.var_dir,'ledger_shadow.sqlite') as c:
        count=int(boundary=='after_commit')
        assert c.execute('SELECT cash FROM accounts WHERE id=?',(account,)).fetchone()[0]==100000+5000*count
        assert c.execute('SELECT COUNT(*) FROM ledger_cash_flow_sources WHERE account_id=?',(account,)).fetchone()[0]==count
        assert c.execute("SELECT COUNT(*) FROM ledger_events WHERE account_id=? AND event_type='DEPOSIT'",(account,)).fetchone()[0]==count
    first=flow(client,account,request);assert first.status_code==200,first.text
    assert flow(client,account,request).json()==first.json()
    child('stop',93)
    restarted=create_app(app.state.var_dir)
    with TestClient(restarted) as recovered:
        recovered.headers['Authorization']='Bearer '+restarted.state.tokens['owner']
        assert recovered.get('/api/v1/runtime-controls').json()['stopped'] is True
        assert flow(recovered,account,request).json()==first.json()
        denied=flow(recovered,account,body(recovered,account,business_key='new-process-key',source_key='new-process-source'))
        assert denied.status_code==409 and 'RUNTIME_STOPPED' in denied.text
    with database(app.state.var_dir,'ledger_shadow.sqlite') as c:
        assert c.execute('SELECT cash FROM accounts WHERE id=?',(account,)).fetchone()[0]==105000
        assert c.execute('SELECT COUNT(*) FROM ledger_cash_flow_sources WHERE account_id=?',(account,)).fetchone()[0]==1
        assert c.execute("SELECT COUNT(*) FROM ledger_events WHERE account_id=? AND event_type='DEPOSIT'",(account,)).fetchone()[0]==1


# These are independent history attacks, not expected values generated by the verifier.
from copy import deepcopy
from fastapi import HTTPException
from apps.api.core import digest
from apps.api.ledger_period_reports import validate_policy_history, verify_period_history
from test_cont49_period_reports import report_input, create, change_policy


def exported_period_history(client,aid):
    response=client.get(f'/api/v1/accounts/{aid}/period-report-history/export')
    assert response.status_code==200,response.text
    return response.json()['snapshot']


def test_history_cannot_drop_policy_that_survives_inside_report(client,report_input):
    aid,request=report_input
    response=create(client,aid,request)
    assert response.status_code==201,response.text
    history=deepcopy(exported_period_history(client,aid))
    assert len(history['reports'])==1 and len(history['policies'])==1
    history['policies']=[];history['policy_commands']=[]
    with pytest.raises(HTTPException) as caught:
        verify_period_history(history,digest(history))
    assert caught.value.detail['code']=='PERIOD_REPORT_HISTORY_POLICY_COVERAGE'


def test_rehashed_second_policy_cannot_register_at_older_event_prefix(client,report_input):
    aid,request=report_input
    change_policy(client,aid,request,['DAILY'])
    history=deepcopy(exported_period_history(client,aid))
    assert len(history['policies'])==2
    policy=history['policies'][1];old_id=policy['id'];p=policy['snapshot']
    # First policy was registered after deposit. The protocol event is an older,
    # individually valid prefix; moving the second policy there violates history order.
    events=history['ledger_bundle']['snapshot']['ledger_events']
    earlier=next(e for e in events if e['event_type']=='LIFECYCLE_PROTOCOL')
    p['registered_head']=earlier['event_hash'];p['registered_max_session']=earlier['trade_date']
    policy['expected_sha256']=digest(p);policy['id']='app_'+policy['expected_sha256'][:32]
    command=next(c for c in history['policy_commands'] if c['policy_id']==old_id)
    command['policy_id']=policy['id']
    command['request_sha256']=digest({
        'business_key':command['business_key'],'expected_head_sha256':p['registered_head'],
        'expected_policy_id':p['previous_policy_id'],
        **{k:p[k] for k in ('enabled_periods','approximation_policy','effective_after_session',
                            'source_evidence_sha256','synthetic')}})
    with pytest.raises(HTTPException) as caught:
        verify_period_history(history,digest(history))
    assert caught.value.detail['code']=='PERIOD_POLICY_HISTORY_ORDER'


def test_readonly_history_verifier_rejects_unreferenced_policy_receipt(client,app,report_input):
    aid,request=report_input
    change_policy(client,aid,request,['DAILY'])
    path=app.state.var_dir/'ledger_shadow.sqlite'
    with sqlite3.connect(path) as c:
        assert c.execute('SELECT COUNT(*) FROM ledger_period_reports WHERE account_id=?',(aid,)).fetchone()[0]==0
        # Deliberate isolated DB corruption; verifier cannot rely only on report references.
        c.execute('DROP TRIGGER ledger_period_policy_commands_update')
        c.execute("UPDATE ledger_period_policy_commands SET request_sha256=? WHERE account_id=?",('0'*64,aid))
        c.execute(schema.definitions()['ledger_period_policy_commands_update'])
    with sqlite3.connect(path.as_uri()+'?mode=ro',uri=True) as c:
        c.row_factory=sqlite3.Row
        with pytest.raises(HTTPException) as caught:
            validate_policy_history(c,aid)
        assert caught.value.detail['code']=='PERIOD_POLICY_COMMAND_INTEGRITY'
        assert c.total_changes==0
