"""I5/I7 actual Linux process admission and isolated durable backup restoration.

Auth HTTP coverage remains in independent tests; child processes invoke the actual
synchronous domain functions with an explicit owner context, never a live gateway.
"""
import json
import os
from pathlib import Path
import select
import subprocess
import sys

import pytest
from fastapi.testclient import TestClient
from apps.api.core import database, digest
from apps.api.main import create_app
from apps.api.platform import create_backup, restore_backup
from apps.api.research_simulation_bindings import validate_command_coverage
from apps.api.research_simulation_replay import build_binding_bundle, verify_binding_bundle
from apps.api.data_withdrawals import withdrawal_status
from test_cont48_bindings import bound_input, register
from test_portfolio_research import ok, post
from test_ledger_lifecycle import command

CHILD = r'''
import json,sys
from pathlib import Path
from types import SimpleNamespace
from fastapi import HTTPException
from apps.api.core import account_coordinator
from apps.api import research_simulation_bindings as bindings
from apps.api import data_withdrawals,platform
p=json.loads(Path(sys.argv[2]).read_text())
var=Path(sys.argv[1]);action=sys.argv[3]
request=SimpleNamespace(app=SimpleNamespace(state=SimpleNamespace(var_dir=var)),
                        state=SimpleNamespace(actor='owner',role='owner'),headers={})
def execute():
    try:
        if action=='apply':
            value=bindings.apply(p['account_id'],p['binding_id'],bindings.ApplyInput.model_validate(p['application']),request)
        elif action=='withdraw':
            value=data_withdrawals.withdraw(p['dataset_id'],data_withdrawals.Withdrawal(
                reason='cross-process explicit withdrawal',expected_sha256=p['dataset_sha256']),request)
        elif action=='stop':
            value=platform.stop(platform.Reason(reason='cross-process explicit STOP'),request)
        else:raise ValueError('unsupported test action')
        print(json.dumps({'action':action,'status':200,'result':value}),flush=True)
    except HTTPException as exc:
        print(json.dumps({'action':action,'status':exc.status_code,'detail':exc.detail}),flush=True)
if sys.argv[4]=='first':
    with account_coordinator(var):
        print('LOCKED',flush=True)
        if sys.stdin.readline().strip()!='COMMIT':raise RuntimeError('missing parent release')
        execute()
else:
    print('ENTERING',flush=True)
    execute()
'''


def _readline(process, expected):
    assert select.select([process.stdout],[],[],20)[0], 'child did not reach barrier'
    value=process.stdout.readline().strip()
    assert value==expected, (value,process.poll())


def _application(binding, key='stable-process-application', index=0):
    return {'target_item_id':binding['binding']['items'][index]['target_item_id'],
            'business_key':key,'expected_head_sha256':binding['binding']['account_head_sha256'],
            'approval_confirmed':True}


@pytest.mark.skipif(os.name!='posix',reason='Linux subprocess evidence; Windows needs native verification')
@pytest.mark.parametrize('mutation',['withdraw','stop'])
@pytest.mark.parametrize('first_action',['mutation','apply'])
def test_actual_process_admission_orders_mutation_and_application(client,app,bound_input,tmp_path,mutation,first_action):
    aid,body,dataset=bound_input;binding,_=register(client,aid,body);bid=binding['binding_id']
    application=_application(binding)
    payload=tmp_path/('admission-'+mutation+'-'+first_action+'.json')
    payload.write_text(json.dumps({'account_id':aid,'binding_id':bid,'application':application,
                                  'dataset_id':dataset['id'],'dataset_sha256':dataset['sha256']}))
    ordered=[mutation,'apply'] if first_action=='mutation' else ['apply',mutation]
    children=[];logs=[]
    try:
        for position,action in enumerate(ordered):
            child=subprocess.Popen([sys.executable,'-u','-c',CHILD,str(app.state.var_dir),str(payload),action,
                                    'first' if position==0 else 'second'],stdin=subprocess.PIPE,stdout=subprocess.PIPE,
                                   stderr=subprocess.PIPE,text=True,env=dict(os.environ,PYTHONDONTWRITEBYTECODE='1'))
            children.append(child)
            _readline(child,'LOCKED' if position==0 else 'ENTERING')
        # The second real mutation must not complete while the first owns admission.
        assert not select.select([children[1].stdout],[],[],0.2)[0], 'second process bypassed admission lock'
        first_out,first_err=children[0].communicate('COMMIT\n',timeout=30)
        logs.append({'action':ordered[0],'exit':children[0].returncode,'stdout':first_out,'stderr':first_err})
        second_out,second_err=children[1].communicate(timeout=30)
        logs.append({'action':ordered[1],'exit':children[1].returncode,'stdout':second_out,'stderr':second_err})
        assert all(row['exit']==0 for row in logs),logs
        results={r['action']:json.loads(r['stdout'].strip()) for r in logs}
        assert results[mutation]['status']==200
        expected_count=int(first_action=='apply')
        assert results['apply']['status']==(200 if expected_count else 409),results
        if not expected_count:
            expected='STRATEGY_RESEARCH_USE_NOT_ELIGIBLE' if mutation=='withdraw' else 'RUNTIME_STOPPED'
            assert results['apply']['detail']['code']==expected
        with database(app.state.var_dir,'ledger_shadow.sqlite') as c:
            assert c.execute('SELECT COUNT(*) FROM orders WHERE account_id=?',(aid,)).fetchone()[0]==expected_count
            assert c.execute('SELECT COUNT(*) FROM research_simulation_applications WHERE binding_id=?',(bid,)).fetchone()[0]==expected_count
            validate_command_coverage(c,aid)
        path='/accounts/'+aid+'/research-bindings/'+bid+'/applications'
        if expected_count:
            # Lost HTTP response/retry returns the original durable result even after revocation/STOP.
            assert ok(client,path,application)==results['apply']['result']
        else:
            again=post(client,path,application);assert again.status_code==409,again.text
        state=client.get('/api/v1/accounts/'+aid+'/research-bindings/'+bid).json()
        if mutation=='withdraw':assert state['current_eligibility']['status']=='BLOCKED'
        else:assert client.get('/api/v1/runtime-controls').json()['stopped'] is True
    finally:
        for child in children:
            if child.poll() is None:
                child.kill();out,err=child.communicate(timeout=10)
                logs.append({'forced_test_child_cleanup':True,'exit':child.returncode,'stdout':out,'stderr':err})
        payload.with_suffix('.process-log.json').write_text(json.dumps(logs,ensure_ascii=False,indent=2))


def _retained_rows(var,aid):
    with database(var,'ledger_shadow.sqlite') as c:
        bindings=[dict(r) for r in c.execute('SELECT * FROM research_simulation_bindings WHERE account_id=? ORDER BY id',(aid,))]
        commands=[dict(r) for r in c.execute('SELECT * FROM research_simulation_commands WHERE account_id=? ORDER BY business_key',(aid,))]
        applications=[dict(r) for r in c.execute('SELECT a.* FROM research_simulation_applications a JOIN research_simulation_bindings b ON b.id=a.binding_id WHERE b.account_id=? ORDER BY a.id',(aid,))]
        return {'bindings':bindings,'commands':commands,'applications':applications,
                'orders':[dict(r) for r in c.execute('SELECT * FROM orders WHERE account_id=? ORDER BY id',(aid,))]}


def test_consistent_backup_restores_new_directory_without_reviving_withdrawal_stop_unknown(client,app,bound_input,tmp_path):
    aid,body,data=bound_input;binding,registration=register(client,aid,body);bid=binding['binding_id']
    application=_application(binding,key='restore-stable-order')
    original=ok(client,'/accounts/'+aid+'/research-bindings/'+bid+'/applications',application)
    order_id=original['order']['id']
    command(client,aid,'/orders/'+order_id+'/simulator-dispatch',{'outcome':'ACK_LOST'})
    ok(client,'/data/snapshots/'+data['id']+'/withdraw',{'expected_sha256':data['sha256'],'reason':'retain withdrawal across backup restore'})
    ok(client,'/runtime-controls/stop',{'reason':'retain STOP and UNKNOWN across restore'})
    before=_retained_rows(app.state.var_dir,aid)
    assert before['orders'][0]['status']=='UNKNOWN'
    backup=create_backup(app.state.var_dir)
    restored=tmp_path/'separate-restored-runtime'
    manifest=restore_backup(app.state.var_dir/'backups'/backup['id'],restored)
    assert manifest['id']==backup['id'] and manifest['credentials_included'] is False
    assert _retained_rows(restored,aid)==before
    assert withdrawal_status(restored,data['id'])['withdrawn'] is True
    with database(restored,'ledger_shadow.sqlite') as c:
        assert c.execute('PRAGMA user_version').fetchone()[0]==4
        validate_command_coverage(c,aid)
        evidence=build_binding_bundle(c,aid,bid)
        assert verify_binding_bundle(evidence['snapshot'],evidence['expected_sha256'])['current_authority_restored'] is False
    restored_app=create_app(restored)
    with TestClient(restored_app) as recovered:
        recovered.headers['Authorization']='Bearer '+restored_app.state.tokens['owner']
        assert recovered.get('/api/v1/runtime-controls').json()['stopped'] is True
        current=recovered.get('/api/v1/accounts/'+aid+'/research-bindings/'+bid).json()
        assert current['current_eligibility']['status']=='BLOCKED'
        assert recovered.get('/api/v1/orders',params={'account_id':aid}).status_code==200
        assert ok(recovered,'/accounts/'+aid+'/research-bindings/'+bid+'/applications',application)==original
        assert ok(recovered,'/accounts/'+aid+'/research-bindings',registration)==binding
        preview=post(recovered,'/accounts/'+aid+'/research-bindings/preview',body)
        assert preview.status_code==409 and 'SIMULATION_RUNTIME_REVIEW_REQUIRED' in preview.text,preview.text
        replacement=post(recovered,'/accounts/'+aid+'/research-bindings',{**registration,'business_key':'restore-must-not-register'})
        assert replacement.status_code==409 and 'SIMULATION_RUNTIME_REVIEW_REQUIRED' in replacement.text,replacement.text
        resume=post(recovered,'/runtime-controls/resume',{'reason':'should remain blocked while order unknown'})
        assert resume.status_code==409 and ('LIFECYCLE_RESTRICTION_ACTIVE' in resume.text or 'LIFECYCLE_ORDER_UNKNOWN' in resume.text),resume.text
        assert recovered.get('/api/v1/runtime-controls').json()['stopped'] is True
        assert len(binding['binding']['items'])>=2,'golden must include an unconsumed target'
        pending=_application(binding,key='must-not-revive',index=1)
        pending['expected_head_sha256']=current['current_account_head_sha256']
        rejected=post(recovered,'/accounts/'+aid+'/research-bindings/'+bid+'/applications',pending)
        assert rejected.status_code==409 and 'SIMULATION_RUNTIME_REVIEW_REQUIRED' in rejected.text,rejected.text
    assert _retained_rows(restored,aid)==before
    assert _retained_rows(app.state.var_dir,aid)==before, 'restore must not rewrite the original runtime'
    (tmp_path/'admission-restoration-evidence.json').write_text(json.dumps({
        'backup_id':backup['id'],'manifest_sha256':digest(manifest),'retained_facts_sha256':digest(before),
        'original_runtime':str(app.state.var_dir),'restored_runtime':str(restored),
        'scope':'LOCAL_SIM_LINUX_NOT_REAL_GATEWAY','withdrawn':True,'stopped':True,'order_status':'UNKNOWN'},indent=2))
