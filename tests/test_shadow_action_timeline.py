"""Actual synthetic economic replay with decision-time action revisions."""
import copy
import pytest
from fastapi import HTTPException
from apps.api.shadow_action_readiness import version_sha256
from tests.test_shadow_engine import fixture,step
from tests.test_cont16_independent import continuous_golden


def timeline(base,term):
    term=copy.deepcopy(term)
    row={'action_id':term['action_id'],'revision':1,'previous_sha256':None,
        'symbol':term['symbol'].replace('.',''),'source_id':'synthetic-timeline',
        'source_event_id':'fixture-1','effective_date':term['ex_date'],
        'available_at':term['available_at'],'received_at':term['available_at'],
        'status':'ANNOUNCED','terms_sha256':version_sha256(term),'raw_sha256':'a'*64,
        'availability_evidence_sha256':'b'*64,'receipt_sha256':'c'*64}
    return {'synthetic':True,'declarations':{'schema_version':'shadow-action-declarations-v1',
        'source_id':'synthetic-timeline','source_event_id':'fixture-1',
        'symbols':[c['symbol'].replace('.','') for c in base['coverage']], 'versions':[row]},
        'terms':{version_sha256(term):term}}


def setup():
    frozen,rows=fixture();_,a,_,_=continuous_golden()
    term=copy.deepcopy(a['actions'][0])
    term.update(announcement_time='2025-01-07T13:00:00+08:00',available_at='2025-01-07T14:00:00+08:00',
        record_date='2025-01-07',ex_date='2025-01-08',pay_date='2025-01-09',cash_per_share='1')
    frozen['action_timeline']=timeline(frozen['action_version'],term)
    return frozen,rows


def revision(frozen,when,*,cash='2',status='ANNOUNCED'):
    t=frozen['action_timeline'];old=t['declarations']['versions'][-1]
    term={**t['terms'][old['terms_sha256']],'available_at':when,'cash_per_share':cash}
    row={**old,'revision':old['revision']+1,'previous_sha256':version_sha256(old),
        'available_at':when,'received_at':when,'terms_sha256':version_sha256(term),'status':status}
    t['terms'][row['terms_sha256']]=term;t['declarations']['versions'].append(row)


def test_later_announcement_enters_actual_daily_ledger_only_after_receipt():
    frozen,rows=setup()
    first=step(frozen,rows,'2025-01-06')
    assert first['new_batch']['action_selection']['selected_versions']==[]
    second=step(frozen,rows,'2025-01-07',first)
    assert second['new_batch']['action_selection']['selected_versions'][0]['revision']==1
    third=step(frozen,rows,'2025-01-08',second)
    fourth=step(frozen,rows,'2025-01-09',third)
    assert fourth['reconciliation']['status']=='EXACT'
    assert fourth['accepted_batches'][:2]==second['accepted_batches']
    assert fourth['canonical_ledger'][:len(second['canonical_ledger'])]==second['canonical_ledger']
    pays=[e for e in fourth['canonical_ledger'] if e['event_type']=='ACTION_PAY']
    assert len(pays)==1 and pays[0]['cash_delta_cents']==50000
    assert fourth['effective_forward_days']==0 and fourth['live_authorized'] is False


def test_future_revision_does_not_change_earlier_economics_or_selection():
    frozen,rows=setup();changed=copy.deepcopy(frozen)
    revision(changed,'2025-01-09T14:00:00+08:00',cash='9')
    a=step(frozen,rows,'2025-01-06');b=step(changed,rows,'2025-01-06')
    a2=step(frozen,rows,'2025-01-07',a);b2=step(changed,rows,'2025-01-07',b)
    assert a2['new_batch']==b2['new_batch']
    assert a2['canonical_ledger']==b2['canonical_ledger']
    assert a2['canonical_fills']==b2['canonical_fills']
    b3=step(changed,rows,'2025-01-08',b2)
    with pytest.raises(HTTPException) as rejected:step(changed,rows,'2025-01-09',b3)
    assert rejected.value.detail['code']=='SHADOW_ACTION_REVISION_AFTER_ACCOUNTED_STAGE'


def test_pre_record_correction_controls_actual_payment():
    frozen,rows=setup();revision(frozen,'2025-01-07T14:30:00+08:00',cash='2')
    state=None
    for day in ('2025-01-06','2025-01-07','2025-01-08','2025-01-09'):state=step(frozen,rows,day,state)
    assert [e['cash_delta_cents'] for e in state['canonical_ledger'] if e['event_type']=='ACTION_PAY']==[100000]
    assert state['accepted_batches'][1]['action_selection']['selected_versions'][0]['revision']==2


def test_pre_record_cancellation_is_tombstone_not_payment():
    frozen,rows=setup();revision(frozen,'2025-01-07T14:30:00+08:00',status='CANCELLED')
    state=None
    for day in ('2025-01-06','2025-01-07','2025-01-08','2025-01-09'):state=step(frozen,rows,day,state)
    assert not any(e['event_type'].startswith('ACTION_') for e in state['canonical_ledger'])
    assert state['accepted_batches'][1]['action_selection']['selected_versions'][0]['status']=='CANCELLED'


def test_late_receipt_cannot_claim_old_record_entitlement():
    frozen,rows=setup()
    frozen['action_timeline']['declarations']['versions'][0]['received_at']='2025-01-08T14:00:00+08:00'
    first=step(frozen,rows,'2025-01-06');second=step(frozen,rows,'2025-01-07',first)
    assert second['new_batch']['action_selection']['selected_versions']==[]
    with pytest.raises(HTTPException) as rejected:step(frozen,rows,'2025-01-08',second)
    assert rejected.value.detail['code']=='SHADOW_ACTION_REVISION_AFTER_ACCOUNTED_STAGE'


def test_terms_digest_tampering_rejected():
    frozen,rows=setup();next(iter(frozen['action_timeline']['terms'].values()))['cash_per_share']='99'
    with pytest.raises(HTTPException) as rejected:step(frozen,rows,'2025-01-06')
    assert rejected.value.detail['code']=='SHADOW_ACTION_TERMS_BINDING'


def test_registered_runtime_decisions_ledger_and_recovery_replay(client,app,monkeypatch,tmp_path):
    from tests.test_shadow_runtime import prepare_shadow,daily
    from test_cont50_data_continuity import post,ok
    from apps.api.core import database
    from apps.api import shadow_runtime as runtime
    from apps.api.paper_recovery_bundle import export_bundle,replay_bundle
    f=prepare_shadow(client,app,monkeypatch)
    with database(app.state.var_dir) as c:content=runtime.strategy(c,f['strategy']['id'])['content']
    base=content['action_version'];terms=[]
    for instrument in content['reference']['instruments']:
        symbol=instrument['exchange']+'.'+instrument['local_code']
        terms.append({'action_id':'runtime-dividend-'+symbol,'instrument_id':instrument['instrument_id'],
            'symbol':symbol,'action_type':'CASH_DIVIDEND','announcement_time':f['dates'][63]+'T13:00:00+08:00',
            'available_at':f['dates'][63]+'T14:00:00+08:00','record_date':f['dates'][64],
            'ex_date':f['dates'][65],'pay_date':f['dates'][66],'cash_per_share':'1','share_ratio':'0',
            'source_version':base['source_version'],'withholding_rate':'0'})
    t=timeline(base,terms[0])
    for term in terms[1:]:
        extra=timeline(base,term);t['declarations']['versions']+=extra['declarations']['versions'];t['terms'].update(extra['terms'])
    created=ok(post(client,'/shadow-strategies',{**f['config'],'action_timeline':t}))
    f['strategy']=created
    ok(post(client,'/shadow-observations',{'strategy_version':created['id'],'snapshot_id':f['data']['id']}))
    results=[]
    for index in range(62,67):
        response=daily(client,f,index);assert response.status_code==200,response.text
        assert response.json()['status']=='COMPLETED'
        results.append(response.json()['result'])
    assert results[0]['new_batch']['action_selection']['selected_versions']==[]
    assert len(results[1]['new_batch']['action_selection']['selected_versions'])==3
    assert results[-1]['canonical_ledger'][:len(results[1]['canonical_ledger'])]==results[1]['canonical_ledger']
    assert sum(e['cash_delta_cents'] for e in results[-1]['canonical_ledger'] if e['event_type']=='ACTION_PAY')>0
    assert results[-1]['reconciliation']['status']=='EXACT'
    ok(post(client,'/shadow-accounts/'+f['account']['id']+'/pause',{'reason':'synthetic timeline replay'}))
    packet=export_bundle(app.state.var_dir,created['id'])
    replay=replay_bundle(packet,expected_sha256=packet['bundle_sha256'])
    assert replay['status']=='EXACT' and len(replay['verified_steps'])==5
    assert replay['effective_real_observation_days']==0 and replay['live_permission'] is False
    import json
    (tmp_path/'runtime-action-evidence.json').write_text(json.dumps({'replay':replay,
        'daily_selections':[r['new_batch']['action_selection'] for r in results],
        'action_ledger':[e for e in results[-1]['canonical_ledger'] if e['event_type'].startswith('ACTION_')]},indent=2))


def test_initial_day_entitlement_is_not_guessed():
    frozen,rows=setup();t=frozen['action_timeline']
    term=copy.deepcopy(next(iter(t['terms'].values())))
    term.update(record_date='2025-01-06',available_at='2025-01-06T14:00:00+08:00',announcement_time='2025-01-06T13:00:00+08:00')
    frozen['action_timeline']=timeline(frozen['action_version'],term)
    with pytest.raises(HTTPException) as rejected:step(frozen,rows,'2025-01-06')
    assert rejected.value.detail['code']=='SHADOW_INITIAL_ACTION_STAGE_UNSUPPORTED'


def test_rehashed_invalid_terms_return_structured_rejection(client,app,monkeypatch):
    from tests.test_shadow_runtime import prepare_shadow
    from test_cont50_data_continuity import post
    from apps.api.core import database
    from apps.api import shadow_runtime as runtime
    f=prepare_shadow(client,app,monkeypatch)
    with database(app.state.var_dir) as c:base=runtime.strategy(c,f['strategy']['id'])['content']['action_version']
    frozen,_=setup();term=copy.deepcopy(next(iter(frozen['action_timeline']['terms'].values())))
    term.update(cash_per_share='-1',source_version=base['source_version'])
    bad=timeline(base,term)
    response=post(client,'/shadow-strategies',{**f['config'],'action_timeline':bad})
    assert response.status_code==422 and 'SHADOW_ACTION_TIMELINE_MALFORMED' in response.text
    with database(app.state.var_dir) as c:
        assert c.execute('SELECT count(*) FROM shadow_strategies WHERE account_id=?',(f['account']['id'],)).fetchone()[0]==1
