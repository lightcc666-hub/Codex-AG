"""Bounded, self-authored synthetic SESSION journey. No market or general recovery.

Run only below a NEW private /tmp directory under an external resource monitor.
Production limits, clocks checks, supervisor and worker code stay unchanged.
Only the selected clean-failure attempt uses the existing test failure helper.
"""
import argparse
import copy
from datetime import date,timedelta
import hashlib
import json
from pathlib import Path
import sys
import time
import uuid

ROOT=Path(__file__).resolve().parents[3]
sys.path[:0]=[str(ROOT),str(ROOT/'tests')]
import pytest
from fastapi.testclient import TestClient
from apps.api import shadow_inputs as inputs,shadow_packed_inputs as packed
from apps.api import shadow_compute,shadow_runtime as runtime,shadow_sessions
from apps.api.core import database,digest
from apps.api.data import DatasetImport
from apps.api.main import create_app
from apps.api.workbench_writer import RuntimeWriter
from tests import test_walkforward_portfolio_research as prep
from tests import test_shadow_explicit_retry as retry
from tests.test_shadow_runtime import prepare_shadow,daily
from tests.test_portfolio_research import ok,post


def scaled_payload(original,sessions):
    value=original().model_dump(mode='json');symbols=sorted({r['symbol'] for r in value['rows']})[:3]
    assert len(symbols)==3
    dates=sorted({r['date'] for r in value['rows']});old=dates[:];day=date.fromisoformat(dates[-1])
    # The existing portfolio/model fixture requires an 80-date held-out axis,
    # including when only six later daily sessions are exercised by the pilot.
    total=max(80,62+sessions)
    while len(dates)<total:
        day+=timedelta(days=1)
        if day.weekday()<5:dates.append(str(day)) # invented fixture calendar, NOT exchange facts
    index={(r['symbol'],r['date']):r for r in value['rows']};rows=[]
    for day in dates[:total]:
        for symbol in symbols:
            row=copy.deepcopy(index[(symbol,day if day in old else old[-1])])
            row.update(date=day,available_at=day+'T15:05:00+08:00')
            if row.get('event_time') is not None:row['event_time']=day+'T15:00:00+08:00'
            rows.append(row)
    value.update(name='self-authored managed V2 long journey fixture',rows=rows)
    return DatasetImport.model_validate(value)


def main():
    parser=argparse.ArgumentParser();parser.add_argument('--output',type=Path,required=True)
    parser.add_argument('--sessions',type=int,choices=(6,60),required=True)
    parser.add_argument('--confirm-synthetic',action='store_true',required=True)
    args=parser.parse_args();out=args.output.absolute()
    if out.exists() or out.is_symlink() or not out.is_relative_to('/tmp') or not out.parent.resolve(strict=True).is_relative_to('/tmp'):
        parser.error('new private /tmp output required')
    out.mkdir(mode=0o700);start=time.monotonic();samples=[];seen={};current={};children=[];peak_live=0
    source_identity=runtime.identity();gap_number=3 if args.sessions==6 else 21;retry_number=4 if args.sessions==6 else 30
    def journal(name,value):
        with (out/name).open('a') as h:h.write(json.dumps(value,ensure_ascii=False)+'\n')
    def live_count():return sum(child.poll() is None for child in children)
    try:
        with RuntimeWriter(out/'runtime'),pytest.MonkeyPatch.context() as patch:
            app=create_app(out/'runtime')
            with TestClient(app) as client:
                client.headers['Authorization']='Bearer '+app.state.tokens['owner']
                original=prep.demo_payload;patch.setattr(prep,'demo_payload',lambda:scaled_payload(original,args.sessions))
                f=prepare_shadow(client,app,patch)
                f['config']={**f['config'],'input_capture':packed.CONTRACT,'compute_mode':'SESSION_SYNTHETIC',
                    'daily_schedule':{**f['config']['daily_schedule'],'start_date':f['dates'][62],
                                      'end_date':f['dates'][62+args.sessions-1],'max_sessions':args.sessions}}
                f['strategy']=ok(client,'/shadow-strategies',f['config'])
                ok(client,'/shadow-observations',{'strategy_version':f['strategy']['id'],'snapshot_id':f['data']['id']})
                assert len(f['strategy']['content']['scheduled_sessions'])==args.sessions
                freeze=inputs.freeze;execute=shadow_compute.execute
                def captured(c,s,row,fence,data,payload,*,operation='advance'):
                    raw=inputs.encode(payload);current.clear();current[(row['id'],operation)]=raw
                    seen[(row['id'],fence,operation)]={'raw_bytes':len(raw),'raw_sha256':hashlib.sha256(raw).hexdigest(),
                                                     'freeze_captured':True,'compute_input_exact':False}
                    return freeze(c,s,row,fence,data,payload,operation=operation)
                def checked_execute(operation,payload,binding,started,**kwargs):
                    nonlocal peak_live
                    key=(binding['run_id'],binding['fence'],operation);raw=inputs.encode(payload)
                    assert raw==current[(binding['run_id'],operation)]
                    assert binding['payload_sha256']==digest(payload) and binding['decision_input_ref'].startswith(packed.PREFIX)
                    seen.setdefault(key,{'raw_bytes':len(raw),'raw_sha256':hashlib.sha256(raw).hexdigest(),'freeze_captured':False})
                    seen[key]['compute_input_exact']=True
                    exchange_start=time.monotonic()
                    try:return execute(operation,payload,binding,started,**kwargs)
                    finally:
                        seen[key]['compute_exchange_seconds']=time.monotonic()-exchange_start
                        session=kwargs.get('_session')
                        if session is not None and session.child is not None:
                            if session.child not in children:children.append(session.child)
                            peak_live=max(peak_live,live_count())
                patch.setattr(inputs,'freeze',captured);patch.setattr(shadow_compute,'execute',checked_execute)
                ledger=[];fills=[];failure=None;retry_proof=None
                for number in range(1,args.sessions+1):
                    tick=time.monotonic();index=61+number;operation='gap' if number==gap_number else 'advance'
                    transport_duplicate=False
                    if number==gap_number:
                        before=ledger[:];account='/shadow-accounts/'+f['account']['id']
                        paused=ok(client,account+'/pause',{'reason':'指定合成长链暂停核对'})
                        assert paused['supervisor_control']['status']=='CHECKPOINTED'
                        with database(app.state.var_dir) as c:history=runtime.check_history(c,f['account']['id'])
                        rejected=daily(client,f,index)
                        assert rejected.status_code==409 and rejected.json()['error']['code']=='SHADOW_SESSION_PAUSED'
                        with database(app.state.var_dir) as c:assert runtime.check_history(c,f['account']['id'])==history
                        path='/api/v1/shadow-strategies/'+f['strategy']['id']+'/recover'
                        body={'through_date':f['dates'][index],'reason':'指定合成缺日，只对账不补成交'};headers={'Idempotency-Key':str(uuid.uuid4())}
                        response=client.post(path,json=body,headers=headers)
                        assert response.status_code==200,response.json().get('error')
                        recovered=response.json();assert recovered['account_remains_paused'] and len(recovered['items'])==1
                        value=recovered['items'][0]
                        assert value['status']=='RECONCILED_MISSING' and value['actual_decision_at'] is None
                        assert value['result']['canonical_fills']==fills
                        assert client.post(path,json=body,headers=headers).json()==recovered;transport_duplicate=True
                        resumed=ok(client,account+'/resume',{'reason':'已核对合成缺日，明确继续'})
                        assert resumed['supervisor_control']['status']=='CHECKPOINTED'
                    elif number==retry_number:
                        fault_dir=out/'injected-clean-failure';fault_dir.mkdir(mode=0o700)
                        run,old=retry.fail_day((client,app,f),patch,fault_dir,index)
                        p=retry.preview(client,run);assert p['input_capture']==packed.CONTRACT
                        assert old.child.poll() is None and old.state=='FAILURE_CHECKPOINTED'
                        journal('transitions.jsonl',{'stage':'KNOWN_CLEAN_FAILURE','session':number,'run_id':run,'live_supervisors':live_count(),'fence':p['source_fence'],'real_forward_days':0})
                        path='/api/v1/shadow-runs/'+run+'/retry';body=retry.body(p);headers={'Idempotency-Key':str(uuid.uuid4())}
                        response=client.post(path,json=body,headers=headers)
                        assert response.status_code==200,response.json().get('error')
                        value=response.json();assert value['fence']==2 and old.state=='CLOSED' and old.child.poll() is not None
                        assert client.post(path,json=body,headers=headers).json()==value;transport_duplicate=True
                        denied=post(client,'/shadow-runs/'+run+'/retry',body);assert denied.status_code==409
                        retry_proof={'run_id':run,'from_fence':1,'to_fence':2,'original_ref':p['decision_input_ref'],
                                     'retry_ref':value['decision_input_ref'],'authorization_sha256':digest(value['retry_authorization']),
                                     'old_supervisor_closed':True,'second_approval_http':denied.status_code}
                    else:
                        response=daily(client,f,index);value=response.json()
                        if response.status_code!=200:
                            failure=value.get('error',{}).get('code','UNKNOWN_HTTP_ERROR')
                            journal('samples.jsonl',{'session':number,'status':'BLOCKED','http':response.status_code,'error':failure,'seconds':time.monotonic()-tick})
                            raise RuntimeError('session '+str(number)+' blocked: '+failure)
                    assert value['status']==('RECONCILED_MISSING' if operation=='gap' else 'COMPLETED')
                    result=value['result'];assert result['reconciliation']['status']=='EXACT'
                    assert result['canonical_ledger'][:len(ledger)]==ledger and result['canonical_fills'][:len(fills)]==fills
                    ledger=result['canonical_ledger'];fills=result['canonical_fills']
                    assert len({r['event_id'] for r in ledger})==len(ledger) and len({r['fill_id'] for r in fills})==len(fills)
                    assert result['effective_forward_days']==0 and value['valid_forward_observation'] is False and value['real_forward_verified'] is False
                    with database(app.state.var_dir) as c:
                        row=c.execute('SELECT * FROM shadow_daily_runs WHERE id=?',(value['id'],)).fetchone();s=runtime.strategy(c,f['strategy']['id'])
                        inputs.verify_existing(c,s,row);payload,envelope=inputs.for_run(c,s,row)
                        raw=inputs.encode(payload);assert raw==current[(row['id'],operation)]
                        assert envelope['contract']==packed.CONTRACT and envelope['account_id']==f['account']['id']
                        committed=c.execute(f'SELECT ref FROM {packed.COMMITS} WHERE run_id=?',(row['id'],)).fetchone()
                        assert committed[0]==value['decision_input_ref']
                        cap=packed.shared_capacity(c)
                        assert cap['v1']['archive_schema']=='ABSENT' and cap['used_bindings']==number+int(number>=retry_number)
                        assert cap['packed_v2']['committed_runs']==number and cap['charged_content_bytes']<=cap['max_content_bytes']
                    session=shadow_sessions.get(app.state.var_dir,value['id'])
                    assert session.state=='CHECKPOINTED' and live_count()==1
                    assert value['compute_process']['binding']['payload_sha256']==digest(payload)
                    if number in (1,args.sessions):
                        again=post(client,'/shadow-runs',{'strategy_version':f['strategy']['id'],'trade_date':f['dates'][index]})
                        assert again.status_code==200 and again.json()==value
                        with database(app.state.var_dir) as c:
                            same=packed.shared_capacity(c);assert same==cap
                        transport_duplicate=True
                        status=client.get('/api/v1/shadow-runs/'+value['id']+'/supervisor')
                        assert status.status_code==200 and status.json()['state']=='MATCHED_AT_CHECK'
                    info=seen[(value['id'],value['fence'],operation)]
                    item={'session':number,'date':f['dates'][index],'operation':operation,'status':value['status'],'fence':value['fence'],
                          'run_id':value['id'],'input_ref':value['decision_input_ref'],**info,'committed_readback_exact':True,
                          'seconds':time.monotonic()-tick,'logical_charged_bytes':cap['charged_content_bytes'],
                          'stored_content_bytes':cap['packed_v2']['stored_content_bytes'],'bindings':cap['used_bindings'],
                          'commits':cap['packed_v2']['committed_runs'],'live_supervisors_after_request':live_count(),
                          'ledger_events':len(ledger),'fills':len(fills),'ledger_sha256':digest(ledger),
                          'duplicate_checked':transport_duplicate,'real_forward_days':0}
                    samples.append(item);journal('samples.jsonl',item);print(json.dumps(item),flush=True)
                # Verify every retained attempt, including the failed parent, after the full chain.
                with database(app.state.var_dir) as c:
                    assert c.execute('SELECT count(*) FROM shadow_daily_runs').fetchone()[0]==args.sessions
                    rows=c.execute(f'SELECT * FROM {packed.BINDINGS} ORDER BY run_id,fence').fetchall()
                    for binding in rows:
                        env=inputs.decode(binding['envelope']);key=(binding['run_id'],binding['fence'],env['operation'])
                        payload,_=packed.read(c,binding['ref'],{k:env[k] for k in ('account_id','strategy_id','run_id','fence','operation')})
                        raw=inputs.encode(payload);assert len(raw)==seen[key]['raw_bytes'] and hashlib.sha256(raw).hexdigest()==seen[key]['raw_sha256']
                    runtime.check_history(c,f['account']['id']);final_capacity=packed.shared_capacity(c)
                assert len(rows)==len(seen)==args.sessions+1 and all(v['compute_input_exact'] for v in seen.values())
                health=client.get('/api/v1/shadow-accounts/'+f['account']['id']+'/health')
                assert health.status_code==200 and health.json()['integrity']['status']=='VERIFIED' and health.json()['effective_forward_days']==0
                review=ok(client,'/shadow-reviews',{'strategy_version':f['strategy']['id']})
                assert review['content']['effective_real_observation_days']==0 and review['content']['frozen_input_contract']==packed.CONTRACT
                status=client.get('/api/v1/shadow-runs/'+samples[-1]['run_id']+'/supervisor')
                assert status.status_code==200 and status.json()['state']=='MATCHED_AT_CHECK'
                assert runtime.identity()==source_identity and shadow_compute.TIMEOUT_SECONDS==30
                summary={'contract':packed.CONTRACT,'compute_mode':'SESSION_SYNTHETIC','symbols':3,'initial_history_sessions':62,
                         'planned_sessions':args.sessions,'completed_sessions':len(samples),'normal_days':args.sessions-1,'gap_days':1,
                         'attempts':len(seen),'commits':final_capacity['packed_v2']['committed_runs'],'capacity':final_capacity,
                         'all_attempt_inputs_exact':True,'all_committed_readbacks_exact':True,'all_ledger_and_fill_prefixes_preserved':True,
                         'all_ids_unique':True,'all_post_request_live_supervisors_one':True,'peak_live_supervisors_seen':peak_live,
                         'supervisor_handles':len(children),'retry':retry_proof,'first_seconds':samples[0]['seconds'],'last_seconds':samples[-1]['seconds'],
                         'elapsed_before_shutdown_seconds':time.monotonic()-start,'database_bytes':(out/'runtime/business.sqlite').stat().st_size,
                         'max_single_input_bytes':max(v['raw_bytes'] for v in seen.values()),'uncompressed_attempt_bytes':sum(v['raw_bytes'] for v in seen.values()),
                         'max_compute_exchange_seconds':max(v['compute_exchange_seconds'] for v in seen.values()),
                         'engine_code_identity':source_identity,'product_compute_timeout_seconds':30,'real_forward_days':0,'live_enabled':False,
                         'scope':'ONE_FIXED_SELF_AUTHORED_SYNTHETIC_JOURNEY_NOT_MARKET_OBSERVATION_OR_GENERAL_RECOVERY'}
                journal('attempts.jsonl',[{'run_id':k[0],'fence':k[1],'operation':k[2],**v} for k,v in seen.items()])
            assert live_count()==0
            summary.update(live_supervisors_after_application_close=0,elapsed_seconds=time.monotonic()-start)
            (out/'result.json').write_text(json.dumps(summary,indent=2)+'\n');print(json.dumps(summary),flush=True)
    except BaseException as exc:
        failure={'completed_sessions':len(samples),'last':samples[-1] if samples else None,'exception':type(exc).__name__,
                 'message':str(exc)[:1500],'elapsed_seconds':time.monotonic()-start,'real_forward_days':0,'engine_code_identity':source_identity,
                 'live_supervisors_after_cleanup':live_count()}
        (out/'failure.json').write_text(json.dumps(failure,indent=2)+'\n');raise


if __name__=='__main__':main()
