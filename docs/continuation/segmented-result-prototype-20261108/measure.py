"""Fresh synthetic oracle 49/50; segmented result/reference ledger only.

The application prepares fixtures and is then closed. No managed daily runs,
old scene reads, production protocol registration or real forward observation.
"""
import argparse
import copy
from datetime import datetime,timedelta
import importlib.util
import json
import os
from pathlib import Path
import subprocess
import sys
import time

HERE=Path(__file__).resolve().parent
sys.path.insert(0,str(HERE))
import codec as w
import reference_store as store
from fastapi import HTTPException


def module(name,path):
    spec=importlib.util.spec_from_file_location(name,path);value=importlib.util.module_from_spec(spec);spec.loader.exec_module(value);return value


def original_bytes(value):
    return json.dumps(value,sort_keys=True,ensure_ascii=False,separators=(',',':'),allow_nan=False).encode()


def state_hash(c):
    # Hash the exact new reference rows, without retaining a DB image or backup.
    h=__import__('hashlib').sha256()
    for table in ('policies','heads','tasks','parts','commits','ledger'):
        for row in c.execute('SELECT * FROM '+table+' ORDER BY 1,2'):
            for item in row:
                value=item if type(item) is bytes else str(item).encode()
                h.update(len(value).to_bytes(8,'big'));h.update(value)
    return h.hexdigest()


def assert_old_previous_limit(raw):
    compact=module('compact_limit',HERE.parent/'compact-previous-prototype-20261108/prototype.py')
    assert w.old.MAX_BYTES==2*1024*1024 and len(raw)>w.old.MAX_BYTES
    try:compact.project(raw)
    except HTTPException as exc:
        assert exc.detail['code']=='SHADOW_INPUT_BYTES'
        return exc.detail
    raise AssertionError('old complete previous reader unexpectedly accepted oversized audit')


def main():
    parser=argparse.ArgumentParser();parser.add_argument('--output',type=Path,required=True)
    args=parser.parse_args();out=args.output.absolute();root=Path(os.environ['SEGMENTED_RESULT_TEST_ROOT']).resolve()
    assert not out.exists() and out.parent.resolve().is_relative_to(root);out.mkdir(mode=0o700)
    start=time.monotonic();source_hashes={p.name:w.sha(p.read_bytes()) for p in HERE.glob('*.py')}
    scale=module('scale',HERE.parent/'packed-input-scale-20261108/measure_scale.py')
    compact=module('compact',HERE.parent/'compact-previous-prototype-20261108/prototype.py')
    frozen,rows,days,strategy=scale.prepare(out,(3,500,True));source=w.digest(rows)
    previous=None;parent=None;observations=[];db=out/'reference.segmented.sqlite';c=store.connect(db,create=True)
    for number,day in enumerate(days[:50],1):
        payload={'frozen':frozen,'accepted_rows':previous['accepted_rows'] if previous else [],
            'accepted_batches':previous['accepted_batches'] if previous else [],'previous':previous,
            'new_rows':[r for r in rows if (r['date']<=day if previous is None else r['date']==day)],
            'session_date':day,'server_decision_at':(datetime.fromisoformat('2026-10-10T00:00:00+08:00')+timedelta(seconds=number)).isoformat(),'mode':'BACKFILL'}
        value=w.shadow_engine.advance_shadow(**payload);raw=original_bytes(value)
        assert value['reconciliation']['status']=='EXACT' and value['effective_forward_days']==0
        with (out/'oracle-progress.jsonl').open('a') as h:h.write(json.dumps({'session':number,'bytes':len(raw),'sha256':w.sha(raw)})+'\n')
        if number>=49:
            b={'account_id':frozen['account']['id'],'strategy_id':strategy,'run_id':f'golden-output-{number}',
                'fence':1,'operation':'advance','trade_date':day,'input_sha256':w.digest(payload),
                'frozen_sha256':value['frozen_sha256'],'source_sha256':source,'owner_sha256':w.sha(b'ISOLATED_TEST_OWNER'),
                'parent_commit_sha256':parent,'result_sha256':w.sha(raw)}
            group=out/f'output-{number}';group.mkdir(mode=0o700)
            with (group/'original.json').open('xb') as h:h.write(raw)
            old_error=None
            try:w.old.encode(value)
            except HTTPException as exc:old_error=exc.detail
            input_bytes=None;projection_equal=None
            if number==50:
                prior_scope={'account_id':b['account_id'],'strategy_id':strategy,'run_id':'golden-output-49','fence':1,'operation':'advance'}
                current_scope={**prior_scope,'run_id':b['run_id']}
                old_raw=original_bytes(previous);descriptor=compact.describe(old_raw,prior_scope,source)
                packet=compact.build(payload,current_scope,descriptor,source);input_bytes=len(packet)
                projected=compact.project(old_raw)
                alternative=w.shadow_engine.advance_shadow(**{**payload,'previous':projected,
                    'accepted_rows':projected['accepted_rows'],'accepted_batches':projected['accepted_batches']})
                projection_equal=original_bytes(alternative)==raw;assert projection_equal
                assert old_error and old_error['details'][0]['code']=='FROZEN_INPUT_BYTES_LIMIT'
            manifest,parts=w.pack(value,b);rebuilt,_=w.reconstruct(manifest,parts,b);assert rebuilt==raw
            (group/'binding.json').write_bytes(w.old.encode(b));(group/'manifest.json').write_bytes(manifest)
            for i,part in enumerate(parts):
                with (group/f'part-{i}.bin').open('xb') as h:h.write(part)
            store.register_fixture(c,b);before=state_hash(c);rollback_verified=False;lost_response=False
            if number==50:
                def fail_head(stage,c):
                    if stage=='after_head_receipt':raise RuntimeError('SYNTHETIC_ATOMIC_FAULT')
                try:store.commit(c,manifest,parts,b,fault=fail_head)
                except RuntimeError as exc:assert str(exc)=='SYNTHETIC_ATOMIC_FAULT'
                else:raise AssertionError('fault not reached')
                assert state_hash(c)==before;rollback_verified=True
                def lose_response(stage,c):
                    if stage=='after_commit':raise RuntimeError('SYNTHETIC_RESPONSE_LOST')
                try:store.commit(c,manifest,parts,b,fault=lose_response)
                except RuntimeError as exc:assert str(exc)=='SYNTHETIC_RESPONSE_LOST';lost_response=True
                else:raise AssertionError('response loss not reached')
            committed=store.commit(c,manifest,parts,b);after=state_hash(c)
            assert store.commit(c,manifest,parts,b)==committed and state_hash(c)==after
            assert store.audit(c,b)==(raw,committed)
            script='''import sys
from pathlib import Path
sys.path.insert(0,sys.argv[1]);import codec as w;import reference_store as s
d=Path(sys.argv[2]);b=w.old.decode((d/sys.argv[3]/'binding.json').read_bytes());c=s.connect(d/'reference.segmented.sqlite');raw,_=s.audit(c,b);sys.stdout.buffer.write(raw)
'''
            process=subprocess.run([sys.executable,'-B','-c',script,str(HERE),str(out),group.name],capture_output=True,timeout=30,check=True)
            assert process.stdout==raw
            observations.append({'oracle_session':number,'original_bytes':len(raw),'original_sha256':w.sha(raw),
                'segments':len(parts),'largest_frame_bytes':max(map(len,parts)),'wire_bytes':sum(map(len,parts)),
                'manifest_bytes':len(manifest),'old_encoder_error':old_error,'compact_input_bytes':input_bytes,
                'compact_engine_full_output_equal':projection_equal,'reconstructed_full_bytes_equal':True,
                'new_process_full_bytes_equal':True,'ledger_events':len(value['canonical_ledger']),
                'atomic_rollback_checked':rollback_verified,'lost_response_checked':lost_response,
                'reference_committed':committed,'charged_reference_bytes':store.charged(c)})
            parent=committed['commit_sha256'];print(json.dumps(observations[-1]),flush=True)
        previous=value
    next_input_error=assert_old_previous_limit(original_bytes(previous))
    assert source_hashes=={p.name:w.sha(p.read_bytes()) for p in HERE.glob('*.py')}
    c.close()
    result={'scope':'NEW_ISOLATED_OUTPUT_CONTRACT_AND_REFERENCE_LEDGER','source_hashes':source_hashes,
        'symbols':3,'prior_history':500,'oracle_steps_computed':50,'reference_commits':2,
        'reference_seed':'FULL_GOLDEN_RESULT_49_NOT_APPLICATION_RECOVERY','managed_daily_runs_started':0,
        'observations':observations,'old_previous_reader_for_next_step_error':next_input_error,
        'elapsed_seconds':time.monotonic()-start,'real_forward_days':0,'production_integrated':False,
        'old_protocols_changed':False,'sixty_sessions_verified':False}
    (out/'result.json').write_text(json.dumps(result,ensure_ascii=False,indent=2)+'\n');print(json.dumps(result),flush=True)


if __name__=='__main__':main()
