"""Actual API capacity run, self-authored synthetic fixtures only.

Requires an external resource monitor and a NEW /tmp output directory. Calendar
extensions below are invented fixture weekdays, never official exchange data.
"""
import argparse
import copy
from datetime import date,timedelta
import hashlib
import json
from pathlib import Path
import sys
import time

ROOT=Path(__file__).resolve().parents[3]
sys.path[:0]=[str(ROOT),str(ROOT/'tests')]
import pytest
from fastapi.testclient import TestClient
from apps.api import shadow_inputs as inputs,shadow_packed_inputs as packed,shadow_engine,shadow_runtime
from apps.api.main import create_app
from apps.api.data import DatasetImport
from tests import test_walkforward_portfolio_research as prep
from tests.test_shadow_runtime import prepare_shadow,daily
from tests.test_portfolio_research import ok


def main():
    parser=argparse.ArgumentParser();parser.add_argument('--output',type=Path,required=True)
    parser.add_argument('--symbols',type=int,choices=(3,6),default=3)
    parser.add_argument('--sessions',type=int,choices=(6,60),default=60)
    parser.add_argument('--confirm-synthetic',action='store_true',required=True)
    args=parser.parse_args();out=args.output.absolute()
    if out.exists() or out.is_symlink() or not out.is_relative_to('/tmp') or not out.parent.resolve(strict=True).is_relative_to('/tmp'):
        parser.error('must use a new private output below /tmp')
    out.mkdir(mode=0o700);start=time.monotonic();samples=[];latest={};app=create_app(out/'runtime')
    with pytest.MonkeyPatch.context() as patch,TestClient(app) as client:
        client.headers['Authorization']='Bearer '+app.state.tokens['owner']
        original=prep.demo_payload
        def scaled():
            value=original().model_dump(mode='json');base=sorted({r['symbol'] for r in value['rows']})
            symbols=base[:args.symbols]+['SH.'+str(600100+n) for n in range(max(0,args.symbols-len(base)))]
            dates=sorted({r['date'] for r in value['rows']});old=dates[:];day=date.fromisoformat(dates[-1])
            while len(dates)<62+args.sessions:
                day+=timedelta(days=1)
                if day.weekday()<5:dates.append(str(day))
            rows=[];index={(r['symbol'],r['date']):r for r in value['rows']}
            for day in dates[:62+args.sessions]:
                for n,symbol in enumerate(symbols):
                    row=copy.deepcopy(index[(base[n%len(base)],day if day in old else old[-1])])
                    row.update(symbol=symbol,date=day,available_at=day+'T15:05:00+08:00')
                    if row.get('event_time') is not None:row['event_time']=day+'T15:00:00+08:00'
                    rows.append(row)
            value.update(name='self-authored standalone compressed capacity fixture',rows=rows)
            return DatasetImport.model_validate(value)
        patch.setattr(prep,'demo_payload',scaled)
        f=prepare_shadow(client,app,patch);config={**f['config'],'input_capture':packed.CONTRACT,
            'daily_schedule':{**f['config']['daily_schedule'],'start_date':f['dates'][62],
                              'end_date':f['dates'][62+args.sessions-1],'max_sessions':args.sessions}}
        f['strategy']=ok(client,'/shadow-strategies',config)
        ok(client,'/shadow-observations',{'strategy_version':f['strategy']['id'],'snapshot_id':f['data']['id']})
        assert len(f['strategy']['content']['scheduled_sessions'])==args.sessions
        assert len(f['strategy']['content']['model']['universe'])==args.symbols
        freeze=inputs.freeze;engine=shadow_engine.advance_shadow
        def captured(c,s,row,fence,data,payload,**kw):
            raw=inputs.encode(payload);latest.update(raw_bytes=len(raw),raw_sha256=hashlib.sha256(raw).hexdigest())
            return freeze(c,s,row,fence,data,payload,**kw)
        def computed(**payload):
            raw=inputs.encode(payload)
            assert len(raw)==latest['raw_bytes'] and hashlib.sha256(raw).hexdigest()==latest['raw_sha256']
            latest['exact_reconstruction']=True;return engine(**payload)
        patch.setattr(inputs,'freeze',captured);patch.setattr(shadow_engine,'advance_shadow',computed)
        prefix=[];raw_total=0;rejected=None
        for n in range(args.sessions):
            latest.clear();tick=time.monotonic();response=daily(client,f,62+n);value=response.json()
            capacity=client.get('/api/v1/shadow-packed-input-capacity');assert capacity.status_code==200,capacity.text
            cap=capacity.json();assert cap['v1']['used_bindings']==0 and cap['v1']['archive_schema']=='ABSENT'
            if response.status_code==200:
                assert value['status']=='COMPLETED' and value['result']['reconciliation']['status']=='EXACT'
                assert value['result']['canonical_ledger'][:len(prefix)]==prefix;prefix=value['result']['canonical_ledger']
                assert value['valid_forward_observation'] is False and value['result']['effective_forward_days']==0
                assert latest.get('exact_reconstruction') is True
                raw_total+=latest['raw_bytes']
            else:
                rejected=value.get('error',{}).get('code');assert rejected in ('SHADOW_INPUT_BUDGET','SHADOW_INPUT_V2_SHARED_BYTE_BUDGET','SHADOW_INPUT_SHARED_PLAN_BUDGET'),value
            item={'session':n+1,'http':response.status_code,'error':rejected,'seconds':time.monotonic()-tick,**latest,
                  'logical_charged_bytes':cap['charged_content_bytes'],'stored_bytes':cap['packed_v2']['stored_content_bytes'],
                  'bindings':cap['used_bindings'],'committed':cap['packed_v2']['committed_runs'],'uncompressed_input_bytes_sum':raw_total,'real_forward_days':0}
            samples.append(item)
            with (out/'samples.jsonl').open('a') as handle:handle.write(json.dumps(item)+'\n')
            print(json.dumps(item),flush=True)
            if rejected:break
        health=client.get('/api/v1/shadow-accounts/'+f['account']['id']+'/health');assert health.status_code==200,health.text
        assert health.json()['integrity']['status']=='VERIFIED' and health.json()['effective_forward_days']==0
        review=ok(client,'/shadow-reviews',{'strategy_version':f['strategy']['id']})
        assert review['content']['frozen_input_contract']==packed.CONTRACT and review['content']['effective_real_observation_days']==0
        result={'contract':packed.CONTRACT,'symbols':args.symbols,'history_sessions':62,'planned_sessions':args.sessions,
                'completed_sessions':len(samples)-bool(rejected),'rejection':rejected,'last':samples[-1],
                'elapsed_seconds':time.monotonic()-start,'database_bytes':(out/'runtime'/'business.sqlite').stat().st_size,
                'all_inputs_exact':all(s.get('exact_reconstruction') is True for s in samples if s['http']==200),
                'all_ledgers_preserve_prefix':True,'real_forward_days':0,'live_enabled':False,
                'scope':'ONE_FIXED_SYNTHETIC_FIXTURE_NOT_ALL_60_DAY_PLANS_OR_MARKET_OBSERVATION',
                'engine_code_identity':shadow_runtime.identity()}
        (out/'result.json').write_text(json.dumps(result,indent=2)+'\n');print(json.dumps(result),flush=True)


if __name__=='__main__':main()
