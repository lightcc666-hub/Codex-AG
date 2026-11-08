"""Fresh synthetic engine boundary probe; no retained database is opened.

Pure engine/codec results are not managed application commits or authentication.
The monitor must configure all runtime/temp/cache paths before Python imports.
"""
from datetime import datetime,timedelta
import importlib.util
import json
import os
from pathlib import Path
import sys

ROOT=Path(__file__).resolve().parents[3]
sys.path[:0]=[str(ROOT),str(ROOT/'tests')]
for name in ('ASHARE_VAR_DIR','TMPDIR','XDG_CACHE_HOME'):
    assert os.environ.get(name,'').startswith('/tmp/ag-authority-audit-'),name
from apps.api import shadow_inputs as inputs,shadow_engine as engine
from apps.api.core import digest
from fastapi import HTTPException


def load(name,path):
    spec=importlib.util.spec_from_file_location(name,path)
    value=importlib.util.module_from_spec(spec);spec.loader.exec_module(value);return value


def canonical(value):
    return json.dumps(value,ensure_ascii=False,sort_keys=True,separators=(',',':'),allow_nan=False).encode()


def rejected(call):
    try:call()
    except HTTPException as exc:
        assert exc.status_code==409 and exc.detail['code'].startswith('SHADOW_INPUT_')
        return exc.detail
    raise AssertionError('old production budget unexpectedly accepted oversize')


def run(out):
    bridge=load('authority_bridge',ROOT/'docs/continuation/segmented-previous-bridge-20261108/bridge.py')
    bridge.code_check();codec=bridge.w
    scale=load('authority_scale',ROOT/'docs/continuation/packed-input-scale-20261108/measure_scale.py')
    frozen,rows,days,strategy=scale.prepare(out,(3,500,True))
    previous=None
    for number,day in enumerate(days[:51],1):
        body={'frozen':frozen,'previous':previous,'accepted_rows':previous['accepted_rows'] if previous else [],
              'accepted_batches':previous['accepted_batches'] if previous else [],
              'new_rows':[r for r in rows if (r['date']<=day if previous is None else r['date']==day)],
              'session_date':day,'server_decision_at':(datetime.fromisoformat('2026-10-10T00:00:00+08:00')+timedelta(seconds=number)).isoformat(),
              'mode':'BACKFILL'}
        value=engine.advance_shadow(**body)
        if number in (1,25,50):print(json.dumps({'phase':'fresh_pure_engine','step':number,'bytes':len(canonical(value))}),flush=True)
        if number==50:old=value;old_raw=canonical(old)
        if number==51:next_body=body;nxt=value
        previous=value
    next_raw=canonical(nxt);assert len(old_raw)>inputs.MAX_BYTES
    binding={'account_id':frozen['account']['id'],'strategy_id':strategy,'run_id':'fresh-boundary-50','fence':1,
             'operation':'advance','trade_date':old['business_date'],'input_sha256':digest('self-authored input expectation'),
             'frozen_sha256':old['frozen_sha256'],'source_sha256':digest(rows),'owner_sha256':digest('SELF_AUTHORED_NOT_AUTH'),
             'parent_commit_sha256':digest('SELF_AUTHORED_NOT_COMMIT'),'result_sha256':digest(old_raw)}
    manifest,frames=codec.pack(old,binding)
    reconstructed,full=codec.reconstruct(manifest,frames,binding);assert reconstructed==old_raw
    assert canonical(engine.advance_shadow(**{**next_body,'previous':full}))==next_raw
    projected=bridge.projection(full)
    assert projected['state_sha256']!=full['state_sha256']
    assert canonical(engine.advance_shadow(**{**next_body,'previous':projected}))==next_raw
    unique_body={k:v for k,v in next_body.items() if k not in ('accepted_rows','accepted_batches')}
    compact_body={**unique_body,'previous':projected}
    production_rejections={'full_result':rejected(lambda:inputs.encode(old)),
        'next_unique_body':rejected(lambda:inputs.encode(unique_body)),
        'audit_decoder':rejected(lambda:inputs.decode(old_raw))}
    faults={}
    for name,broken in (('missing',frames[:-1]),('reordered',list(reversed(frames))),
                       ('corrupt',[frames[0][:-1]+bytes([frames[0][-1]^1]),*frames[1:]])):
        try:codec.reconstruct(manifest,broken,binding)
        except codec.Rejected as exc:faults[name]=str(exc)
        else:raise AssertionError('segmented damage accepted')
    try:codec.reconstruct(manifest,frames,{**binding,'account_id':'foreign'})
    except codec.Rejected as exc:faults['cross_account']=str(exc)
    else:raise AssertionError('foreign account accepted')
    assert len(faults)==4
    return {'scope':'FRESH_PURE_ENGINE_AND_CODEC_NOT_MANAGED_AUTHORITY',
        'retained_database_opened':False,'self_authored_symbols':3,'prior_history_sessions':500,
        'pure_engine_steps':51,'day50_bytes':len(old_raw),'day51_bytes':len(next_raw),'segments_50':len(frames),
        'next_unique_body_bytes':len(canonical(unique_body)),'projected_previous_bytes':len(inputs.encode(projected)),
        'compact_next_body_bytes':len(inputs.encode(compact_body)),
        'full_and_projected_engine_match_original_51':True,'projection_hash_is_not_full_state_hash':True,
        'old_production_rejections':production_rejections,'segmented_negative_cases':faults,
        'managed_segmented_commits':0,'real_forward_days':0,'authority_mode':'NOT_IMPLEMENTED_OR_ENABLED'}


if __name__=='__main__':
    out=Path(sys.argv[1]);assert out.is_absolute() and str(out).startswith('/tmp/ag-authority-audit-') and not out.exists()
    out.mkdir(mode=0o700);result=run(out)
    (out/'result.json').write_text(json.dumps(result,ensure_ascii=False,indent=2)+'\n');print(json.dumps(result,ensure_ascii=False))
