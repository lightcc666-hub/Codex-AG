"""Fresh 3-symbol/500-history goldens, bridge50..60, separate limited DB probe."""
import argparse
from datetime import datetime, timedelta
import json
import os
from pathlib import Path
import subprocess
import sys
import time

HERE=Path(__file__).resolve().parent
sys.path.insert(0,str(HERE))
import bridge as b
w=b.w; store=b.store
spec=b.importlib.util.spec_from_file_location('previous_measure',b.SEGMENTS/'measure.py')
prior=b.importlib.util.module_from_spec(spec);spec.loader.exec_module(prior)
MAX_SCENE_BYTES=96*1024*1024


def source_reader(directory):
    def read(parent,kind,index,limit):
        path=directory/('manifest.json' if kind=='manifest' else f'part-{index}.bin')
        with path.open('rb') as h:return h.read(limit+1)
    return read


def check_space(out):
    actual=sum(p.stat().st_size for p in out.rglob('*') if p.is_file())
    w.require(actual < MAX_SCENE_BYTES,'SCENE_BUDGET')
    stat=os.statvfs('/workspace');w.require(stat.f_bavail*stat.f_frsize>=1024**3,'DEVELOPER_FLOOR')
    return actual


def reserve_files(out, files):
    """Preflight THIS group's payload plus conservative per-file allocation.

    Single test writer only. This is not an OS reservation for SQLite journals
    or unrelated concurrent writers; their bounded DB limits/outer monitor are
    still needed. The whole-scene 96MiB value remains a checkpoint threshold.
    """
    current=check_space(out)
    increment=sum(len(raw)+4096 for raw in files.values())
    w.require(current+increment < MAX_SCENE_BYTES,'SCENE_FILE_RESERVATION')
    stat=os.statvfs(out)
    w.require(stat.f_bavail*stat.f_frsize >= increment,'TMP_FILE_RESERVATION')
    return increment


def save(group,value,binding,manifest,frames,packet=None,receipt=None):
    files={'original.json':w.canonical(value),'binding.json':w.old.encode(binding),'manifest.json':manifest}
    if packet is not None:files['input.json']=packet;files['bridge-receipt.json']=w.old.encode(receipt)
    files.update({f'part-{i}.bin':frame for i,frame in enumerate(frames)})
    reserve_files(group.parent,files)
    group.mkdir(mode=0o700)
    for name,raw in files.items():
        with (group/name).open('xb') as h:h.write(raw)


def recheck_chain(out,stop,source,owner):
    """Sequential bounded audit of every retained original, not a DB commit."""
    previous=None;previous_descriptor=None;observations=[]
    for number in range(49,stop+1):
        group=out/f'output-{number}';binding=w.old.decode((group/'binding.json').read_bytes())
        manifest=(group/'manifest.json').read_bytes();m=w.manifest_check(manifest,binding)
        frames=[source_reader(group)(None,'frame',i,w.HEADER.size+p['bytes']) for i,p in enumerate(m['segments'])]
        raw,value=w.reconstruct(manifest,frames,binding)
        with (group/'original.json').open('rb') as h:golden=h.read(w.MAX_RAW_BYTES+1)
        assert raw==golden and binding['source_sha256']==source and binding['owner_sha256']==owner
        if previous is not None:
            with (group/'input.json').open('rb') as h:packet=h.read(w.old.MAX_BYTES+1)
            p=w.old.decode(packet);b.context_check(p)
            assert binding['input_sha256']==w.sha(packet)
            assert p['parent']==previous_descriptor
            assert p['input']['previous']==b.projection(previous)
            assert b.expected_binding(packet,w.sha(raw))==binding
            for key in ('canonical_ledger','canonical_fills','valuation_checkpoints','risk_observations','accepted_rows','accepted_batches'):
                assert value[key][:len(previous[key])]==previous[key],key
        previous=value;previous_descriptor=b.descriptor(manifest,value,binding)
        observations.append({'step':number,'bytes':len(raw),'sha256':w.sha(raw),'full_original_and_prefix_equal':True})
    return observations


def main():
    parser=argparse.ArgumentParser();parser.add_argument('--output',type=Path,required=True);args=parser.parse_args()
    out=args.output.absolute();root=Path(os.environ['SEGMENTED_RESULT_TEST_ROOT']).resolve()
    assert not out.exists() and out.parent.resolve().is_relative_to(root);out.mkdir(mode=0o700)
    start=time.monotonic();code={p.name:w.sha(p.read_bytes()) for p in HERE.glob('*.py')}
    scale=prior.module('fresh_scale',HERE.parent/'packed-input-scale-20261108/measure_scale.py')
    frozen,rows,days,strategy=scale.prepare(out,(3,500,True))
    source=w.digest(rows);owner=w.sha(b'ISOLATED_BRIDGE_OWNER')
    previous=None;parent_manifest=None;parent_frames=None;parent_binding=None
    observations=[];commits=[];db_stopped=None;bridge_stopped=None;last_completed=49
    c=store.connect(out/'reference.segmented.sqlite',create=True)
    for number,day in enumerate(days[:60],1):
        step_start=time.monotonic();check_space(out)
        body={'frozen':frozen,'session_date':day,'new_rows':[r for r in rows if (r['date']<=day if previous is None else r['date']==day)],
            'server_decision_at':(datetime.fromisoformat('2026-10-10T00:00:00+08:00')+timedelta(seconds=number)).isoformat(),'mode':'BACKFILL'}
        oracle=w.shadow_engine.advance_shadow(**body,previous=previous,
            accepted_rows=previous['accepted_rows'] if previous else [],accepted_batches=previous['accepted_batches'] if previous else [])
        original=prior.original_bytes(oracle)
        with (out/'oracle-progress.jsonl').open('a') as h:h.write(json.dumps({'step':number,'bytes':len(original),'sha256':w.sha(original)})+'\n')
        if number<49:previous=oracle;continue
        packet=None;receipt=None
        if number==49:
            binding={'account_id':frozen['account']['id'],'strategy_id':strategy,'run_id':'bridge-golden-49',
                'fence':1,'operation':'advance','trade_date':day,'input_sha256':w.digest(body),
                'frozen_sha256':oracle['frozen_sha256'],'source_sha256':source,'owner_sha256':owner,
                'parent_commit_sha256':None,'result_sha256':w.sha(original)}
            manifest,frames=w.pack(oracle,binding)
        else:
            scope={'account_id':frozen['account']['id'],'strategy_id':strategy,'run_id':f'bridge-golden-{number}','fence':1,'operation':'advance'}
            try:
                packet=b.build(body,scope,parent_manifest,parent_frames,parent_binding,source,owner)
                binding=b.expected_binding(packet,w.sha(original))
                manifest,frames,receipt=b.execute(packet,binding,source_reader(out/f'output-{number-1}'),
                    lambda expected,stage:w.digest(rows)==source and expected['source_sha256']==source and expected['owner_sha256']==owner)
                reconstructed,_=w.reconstruct(manifest,frames,binding)
                assert reconstructed==original
            except (w.Rejected,prior.HTTPException) as exc:
                bridge_stopped={'step':number,'type':type(exc).__name__,'error':str(exc)}
                break
        group=out/f'output-{number}';save(group,oracle,binding,manifest,frames,packet,receipt)
        reference_committed=False
        if db_stopped is None:
            store.register_fixture(c,binding);before=prior.state_hash(c)
            try:
                committed=store.commit(c,manifest,frames,binding)
                assert committed==store.receipt(binding,manifest,oracle)
                after=prior.state_hash(c)
                assert store.commit(c,manifest,frames,binding)==committed and prior.state_hash(c)==after
                assert store.audit(c,binding)==(original,committed)
                commits.append(number);reference_committed=True
            except w.Rejected as exc:
                assert str(exc)=='REFERENCE_QUOTA_RESERVATION' and prior.state_hash(c)==before
                db_stopped={'step':number,'code':str(exc),'transaction_unchanged':True,
                    'ready_task_retained':True,'charged_bytes':store.charged(c),'further_writes':False}
        observations.append({'step':number,'input_bytes':len(packet) if packet else None,'output_bytes':len(original),
            'segments':len(frames),'largest_frame':max(map(len,frames)),'logical_work_bytes':receipt['logical_work_bytes'] if receipt else None,
            'result_sha256':w.sha(original),'complete_bytes_equal':True,'ledger_events':len(oracle['canonical_ledger']),
            'reference_committed':reference_committed,'parent_evidence':b.KIND,
            'elapsed_seconds':time.monotonic()-step_start,'scene_bytes':check_space(out)})
        with (out/'bridge-progress.jsonl').open('a') as h:h.write(json.dumps(observations[-1])+'\n')
        print(json.dumps(observations[-1]),flush=True)
        previous=oracle;parent_manifest=manifest;parent_frames=frames;parent_binding=binding;last_completed=number
    # Capacity rejection must not be silently converted into reference success.
    assert commits==[49,50,51] and db_stopped and db_stopped['step']==52
    c.close()
    audit=recheck_chain(out,last_completed,source,owner)
    script='''import sys,json
from pathlib import Path
sys.path.insert(0,sys.argv[1]);import measure as t
b=t.b;w=b.w;out=Path(sys.argv[2]);n=int(sys.argv[3]);d=out/f'output-{n}'
p=(d/'input.json').read_bytes();e=w.old.decode((d/'binding.json').read_bytes())
m,parts,r=b.execute(p,e,t.source_reader(out/f'output-{n-1}'),lambda context,stage:context['source_sha256']==sys.argv[4])
raw,_=w.reconstruct(m,parts,e)
assert raw==(d/'original.json').read_bytes()
assert r['persistent_commit'] is False
print(json.dumps({'step':n,'full_bytes_equal':True,'sha256':w.sha(raw),'logical_work_bytes':r['logical_work_bytes'],'persistent_commit':False}))
'''
    process=subprocess.run([sys.executable,'-B','-c',script,str(HERE),str(out),str(last_completed),source],capture_output=True,text=True,timeout=60,check=True)
    assert code=={p.name:w.sha(p.read_bytes()) for p in HERE.glob('*.py')};b.code_check()
    result={'scope':'ISOLATED_GOLDEN_BRIDGE_NOT_MANAGED_RUN','base_head':'3d419d73df71c782f614024eb18bf6e103ece0e2',
        'source_hashes':code,'symbols':3,'prior_history':500,'oracle_steps':number,'bridge_equal_steps':[x['step'] for x in observations if x['step']>=50],
        'bridge_stopped':bridge_stopped,'reference_seed_step':49,'reference_committed_steps':commits,'reference_stopped':db_stopped,
        'observations':observations,'full_audit_recheck':audit,'new_process_reexecution':json.loads(process.stdout),
        'old_previous_reader_still_rejects':prior.assert_old_previous_limit(prior.original_bytes(previous)),
        'source_controls':'SELF_AUTHORED_CALLBACK_NOT_GOVERNANCE','production_changed':False,'managed_daily_runs':0,
        'real_forward_days':0,'sixty_managed_sessions_verified':False,'elapsed_seconds':time.monotonic()-start,'scene_bytes':check_space(out)}
    (out/'result.json').write_text(json.dumps(result,ensure_ascii=False,indent=2)+'\n')
    print(json.dumps(result),flush=True)


if __name__=='__main__':main()
