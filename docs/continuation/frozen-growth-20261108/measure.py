"""Bounded synthetic capacity measurement; production limits are never patched.

Run only under an external resource monitor. Each --output must be a NEW private
directory under /tmp. This developer experiment imports the existing test data
builders; it is not a user data importer or a 60-day market observation.
"""
import argparse
import copy
from datetime import date,timedelta
import hashlib
import json
from pathlib import Path
import sys
import time

REPO=Path(__file__).resolve().parents[3]
sys.path[:0]=[str(REPO),str(REPO/'tests')]
import pytest
from fastapi import HTTPException
from fastapi.testclient import TestClient
from apps.api import shadow_inputs as inputs,shadow_runtime as runtime
from apps.api.core import database,digest
from apps.api.data import DatasetImport
from apps.api.main import create_app
from tests import test_walkforward_portfolio_research as prep
from tests.test_shadow_runtime import prepare_shadow,daily
from tests.test_portfolio_research import ok


def canonical(value):
    return json.dumps(value,ensure_ascii=False,sort_keys=True,separators=(',',':'),allow_nan=False).encode()


def measure(value):
    nodes=0;depth=0;pending=[(value,0)]
    while pending:
        item,level=pending.pop();nodes+=1;depth=max(depth,level)
        if isinstance(item,dict):pending.extend((x,level+1) for x in item.values())
        elif isinstance(item,list):pending.extend((x,level+1) for x in item)
    encoded=canonical(value)
    return {'bytes':len(encoded),'nodes':nodes,'depth':depth,'sha256':hashlib.sha256(encoded).hexdigest()}


def main():
    parser=argparse.ArgumentParser();parser.add_argument('--output',required=True,type=Path)
    parser.add_argument('--symbols',required=True,type=int,choices=(2,3,6,12))
    parser.add_argument('--history',required=True,type=int,choices=(62,122))
    parser.add_argument('--sessions',type=int,default=60,choices=(6,60))
    parser.add_argument('--capture',default='FROZEN_V1',choices=('FROZEN_V1','NONE'))
    parser.add_argument('--probe-dedup',action='store_true',help='memory-only design measurement; never changes the runtime input')
    parser.add_argument('--confirm-synthetic',action='store_true',required=True)
    args=parser.parse_args();root=args.output.absolute()
    if (root.exists() or root.is_symlink() or not root.is_relative_to('/tmp')
            or not root.parent.resolve(strict=True).is_relative_to('/tmp')):
        parser.error('output must be a new directory under /tmp')
    root.mkdir(mode=0o700)
    if not root.resolve().is_relative_to('/tmp'):raise RuntimeError('output parent escaped /tmp')
    started=time.monotonic();latest={};samples=[];raw_total=0
    if args.probe_dedup:
        from dedup_probe import Probe
        probe=Probe()
    else:probe=None
    app=create_app(root/'runtime')
    with pytest.MonkeyPatch.context() as patch,TestClient(app) as client:
        client.headers['Authorization']='Bearer '+app.state.tokens['owner']
        original=prep.demo_payload
        def scaled():
            source=original().model_dump(mode='json');original_symbols=sorted({r['symbol'] for r in source['rows']})
            symbols=original_symbols[:args.symbols]
            symbols+=['SH.'+str(600100+n) for n in range(args.symbols-len(symbols))]
            old_dates=sorted({r['date'] for r in source['rows']});dates=old_dates[:]
            day=date.fromisoformat(dates[-1]);wanted=args.history+args.sessions
            while len(dates)<wanted:
                day+=timedelta(days=1)
                if day.weekday()<5:dates.append(str(day))
            bykey={(r['symbol'],r['date']):r for r in source['rows']};rows=[]
            for day in dates[:wanted]:
                for index,symbol in enumerate(symbols):
                    old_symbol=original_symbols[index%len(original_symbols)]
                    row=copy.deepcopy(bykey[(old_symbol,day if day in old_dates else old_dates[-1])])
                    row.update(symbol=symbol,date=day,available_at=day+'T15:05:00+08:00')
                    if row.get('event_time') is not None:row['event_time']=day+'T15:00:00+08:00'
                    rows.append(row)
            source.update(name='self-authored capacity measurement',rows=rows)
            return DatasetImport.model_validate(source)
        patch.setattr(prep,'demo_payload',scaled)
        f=prepare_shadow(client,app,patch)
        config=copy.deepcopy(f['config']);config.update(input_capture=args.capture,name='synthetic capacity measurement')
        config['daily_schedule'].update(start_date=f['dates'][args.history],end_date=f['dates'][args.history+args.sessions-1],max_sessions=args.sessions)
        f['strategy']=ok(client,'/shadow-strategies',config)
        ok(client,'/shadow-observations',{'strategy_version':f['strategy']['id'],'snapshot_id':f['data']['id']})
        content=f['strategy']['content']
        assert len(content['scheduled_sessions'])==args.sessions
        assert len(content['model']['universe'])==args.symbols
        assert set(content['model']['universe'])==set(content['policy']['allowed_symbols'])
        assert set(content['policy']['allowed_symbols'])=={x['exchange']+'.'+x['local_code'] for x in content['reference']['instruments']}
        def capture(payload):
            latest['payload']=measure(payload)
            latest['component_bytes']={k:len(canonical(v)) for k,v in payload.items()}
            previous=payload.get('previous')
            latest['previous_component_bytes']={k:len(canonical(v)) for k,v in (previous or {}).items()}
            latest['rows']=len(payload.get('accepted_rows',[]));latest['new_rows']=len(payload.get('new_rows',[]))
            latest['batches']=len(payload.get('accepted_batches',[]))
            latest['duplicate_prefix_fields']=(previous is not None and payload['accepted_rows']==previous['accepted_rows'] and payload['accepted_batches']==previous['accepted_batches'])
            try:inputs.encode(payload);latest['v1_payload_encoding']='WITHIN_LIMITS'
            except HTTPException as exc:latest['v1_payload_encoding']=exc.detail['code']
            if probe is not None:
                try:latest['dedup_design_probe']=probe.observe(payload)
                except (HTTPException,ValueError) as exc:
                    latest['dedup_design_probe']={'status':'BLOCKED','reason':str(exc),'production_enabled':False}
        original_freeze=inputs.freeze;original_store=inputs._store;original_compute=runtime.compute_for_run
        def frozen(c,s,row,fence,data,payload,**kwargs):
            capture(payload)
            return original_freeze(c,s,row,fence,data,payload,**kwargs)
        def stored(c,envelope,content):
            latest['envelope']=measure(envelope)
            return original_store(c,envelope,content)
        def computed(var,s,row,fence,data,operation,payload,**kwargs):
            if args.capture=='NONE':capture(payload)
            return original_compute(var,s,row,fence,data,operation,payload,**kwargs)
        patch.setattr(inputs,'freeze',frozen);patch.setattr(inputs,'_store',stored);patch.setattr(runtime,'compute_for_run',computed)
        def counts():
            with database(app.state.var_dir) as c:
                cap=inputs.capacity(c)
                cap['daily_rows']=c.execute('SELECT count(*) FROM shadow_daily_runs').fetchone()[0]
                state=runtime.strategy(c,f['strategy']['id'])['state']
                cap['account_state_sha256']=digest(state) if state else None
                return cap
        status='NOT_STARTED';rejected=None;prior_ledger=[]
        for n in range(args.sessions):
            latest.clear();before=counts();tick=time.monotonic()
            response=daily(client,f,args.history+n);after=counts()
            value=response.json();status=value.get('status');error=value.get('error',{}).get('code')
            if n==0:assert latest['rows']==0 and latest['new_rows']==args.symbols*(args.history+1)
            if response.status_code==200:
                assert status=='COMPLETED' and value['result']['reconciliation']['status']=='EXACT'
                assert value['result']['canonical_ledger'][:len(prior_ledger)]==prior_ledger
                prior_ledger=value['result']['canonical_ledger']
                assert value['result']['effective_forward_days']==0 and value['valid_forward_observation'] is False
                raw_total+=latest['payload']['bytes']
            else:
                assert error in ('SHADOW_INPUT_BUDGET','SHADOW_INPUT_PLAN_BINDINGS_BUDGET'),value
                assert after==before # rejected reservation publishes no partial archive/day/state
                rejected=n+1
            item={'session':n+1,'date':f['dates'][args.history+n],'http':response.status_code,'status':status,'error':error,
                  'elapsed_seconds':time.monotonic()-tick,**copy.deepcopy(latest),
                  'used_bindings':after['used_bindings'],'blob_bytes':after['blob_content_bytes'],
                  'envelope_bytes':after['binding_content_bytes'],'stored_bytes':after['used_content_bytes'],
                  'committed_runs':after['committed_runs'],'account_state_sha256':after['account_state_sha256'],
                  'reference_payload_bytes_sum':raw_total,'real_forward_days':0}
            samples.append(item)
            with (root/'samples.jsonl').open('a') as log:log.write(json.dumps(item,ensure_ascii=False)+'\n')
            print(json.dumps({k:item[k] for k in ('session','http','error','elapsed_seconds','payload','stored_bytes')}),flush=True)
            if rejected:break
        result={'schema':'synthetic-capacity-measurement-v1','symbols':args.symbols,'history_sessions_before_first':args.history,
            'planned_sessions':args.sessions,'capture':args.capture,'completed_sessions':len(samples)-bool(rejected),'first_rejected_session':rejected,
            'rows_in_snapshot':f['data']['row_count'],'limits':{'bindings':inputs.MAX_BINDINGS,'stored_bytes':inputs.MAX_STORED_BYTES,'single_bytes':inputs.MAX_BYTES,'nodes':inputs.MAX_NODES,'depth':inputs.MAX_DEPTH},
            'last_measurement':samples[-1],'elapsed_seconds':time.monotonic()-started,'real_forward_days':0,'live_enabled':False,
            'none_is_reference_only':args.capture=='NONE','sixty_frozen_sessions_passed':args.capture=='FROZEN_V1' and len(samples)==60 and not rejected}
        (root/'result.json').write_text(json.dumps(result,ensure_ascii=False,indent=2)+'\n')
        print(json.dumps(result,ensure_ascii=False),flush=True)


if __name__=='__main__':main()
