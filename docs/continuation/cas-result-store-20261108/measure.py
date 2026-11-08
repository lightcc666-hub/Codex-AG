"""Fresh engine goldens -> 60 bounded reference commits -> new-process audit."""
import argparse
from datetime import datetime,timedelta
import importlib.util
import json
import os
from pathlib import Path
import subprocess
import sys
import time

HERE=Path(__file__).resolve().parent;sys.path.insert(0,str(HERE))
import store as s
w=s.w


def module(name,path):
    spec=importlib.util.spec_from_file_location(name,path);m=importlib.util.module_from_spec(spec);spec.loader.exec_module(m);return m


def raw_json(value):return json.dumps(value,ensure_ascii=False,sort_keys=True,separators=(',',':'),allow_nan=False).encode()


def fingerprint(c):
    h=__import__('hashlib').sha256()
    for table in s.TABLES:
        for row in c.execute('SELECT * FROM '+table+' ORDER BY 1'):
            for v in row:
                raw=v if type(v) is bytes else str(v).encode();h.update(len(raw).to_bytes(8,'big'));h.update(raw)
    return h.hexdigest()


def preflight(out,addition=0):
    used=sum(p.stat().st_size for p in out.rglob('*') if p.is_file())
    w.require(used+addition+32*1024*1024<192*1024*1024,'SCENE_FILE_BUDGET')
    st=os.statvfs('/workspace');w.require(st.f_bavail*st.f_frsize>1024**3,'DEVELOPER_FLOOR')
    return used


def main():
    parser=argparse.ArgumentParser();parser.add_argument('--output',type=Path,required=True);args=parser.parse_args()
    out=args.output.absolute();root=Path(os.environ['CAS_RESULT_TEST_ROOT']).resolve()
    assert out.parent.resolve().is_relative_to(root) and not out.exists();out.mkdir(mode=0o700)
    started=time.monotonic();sources={p.name:w.sha(p.read_bytes()) for p in HERE.glob('*.py')}
    engine_sources={name:w.sha((s.ROOT/name).read_bytes()) for name in ('apps/api/shadow_engine.py','apps/api/shadow_action_timeline.py')}
    scale=module('scale_cas',HERE.parent/'packed-input-scale-20261108/measure_scale.py')
    frozen,rows,days,strategy=scale.prepare(out,(3,500,True));source=w.digest(rows);owner=w.sha(b'CAS_REFERENCE_SYNTHETIC_OWNER')
    c=s.connect(out/'history.cas.sqlite',True);previous=None;parent=None;observations=[];stopped=None
    for number,day in enumerate(days[:60],1):
        preflight(out);step=time.monotonic()
        body={'frozen':frozen,'accepted_rows':previous['accepted_rows'] if previous else [],
            'accepted_batches':previous['accepted_batches'] if previous else [],'previous':previous,
            'new_rows':[r for r in rows if (r['date']<=day if previous is None else r['date']==day)],
            'session_date':day,'server_decision_at':(datetime.fromisoformat('2026-10-10T00:00:00+08:00')+timedelta(seconds=number)).isoformat(),'mode':'BACKFILL'}
        value=w.shadow_engine.advance_shadow(**body);raw=raw_json(value)
        binding={'account_id':frozen['account']['id'],'strategy_id':strategy,'run_id':f'cas-golden-{number:02}',
            'fence':1,'operation':'advance','trade_date':day,'input_sha256':w.digest(body),
            'frozen_sha256':value['frozen_sha256'],'source_sha256':source,'owner_sha256':owner,
            'parent_commit_sha256':parent,'result_sha256':w.sha(raw)}
        manifest,frames=w.pack(value,binding);assert w.reconstruct(manifest,frames,binding)[0]==raw
        # Mixed modes consume one pool; the RAW output at step1 proves there is
        # no synthetic legacy counter or separate uncharged byte allowance.
        storage=s.MODES[0] if number==1 else s.MODES[1]
        preflight(out,len(raw)+len(manifest)+len(w.old.encode(binding))+3*4096)
        group=out/f'golden-{number:02}';group.mkdir(mode=0o700)
        for name,data in {'original.json':raw,'binding.json':w.old.encode(binding),'manifest.json':manifest}.items():
            with (group/name).open('xb') as h:h.write(data)
        s.register(c,binding,storage);before=fingerprint(c);commit_start=time.monotonic()
        print(json.dumps({'phase':'commit_start','step':number,'raw_bytes':len(raw),'usage':s.usage(c)}),flush=True)
        try:receipt=s.commit(c,manifest,frames,binding,storage)
        except (w.Rejected,w.old.HTTPException) as exc:
            assert fingerprint(c)==before
            stopped={'step':number,'error':str(exc),'transaction_unchanged':True};break
        commit_seconds=time.monotonic()-commit_start
        assert receipt['result_sha256']==w.sha(raw) and value['effective_forward_days']==0
        assert s.old.ledger_rows(c,binding['account_id'])==value['canonical_ledger']
        assert w.digest(rows)==source
        q=s.usage(c);observation={'step':number,'storage':storage,'raw_bytes':len(raw),'result_sha256':w.sha(raw),
            'commit_sha256':receipt['commit_sha256'],'usage':q,'commit_seconds':commit_seconds,'step_seconds':time.monotonic()-step,
            'ledger_events':len(value['canonical_ledger']),'complete_bytes_checked_in_commit':True,'scene_bytes':preflight(out)}
        observations.append(observation)
        with (out/'progress.jsonl').open('a') as h:h.write(json.dumps(observation)+'\n')
        print(json.dumps(observation),flush=True)
        parent=receipt['commit_sha256'];previous=value
    repeated=False
    if stopped is None:
        before=fingerprint(c);assert s.commit(c,manifest,frames,binding,storage)==receipt and fingerprint(c)==before;repeated=True
    c.close()
    script='''import json,sys
from pathlib import Path
sys.path.insert(0,sys.argv[1]);import store as s
d=Path(sys.argv[2]);count=int(sys.argv[3]);account=sys.argv[4];seen=[];c=s.connect(d/'history.cas.sqlite')
def observer(binding,raw,receipt):
 n=int(binding['run_id'].rsplit('-',1)[1]);group=d/f'golden-{n:02}'
 with (group/'original.json').open('rb') as h:original=h.read(s.w.MAX_RAW_BYTES+1)
 assert raw==original and binding==s.w.old.decode((group/'binding.json').read_bytes())
 assert receipt['manifest_sha256']==s.w.sha((group/'manifest.json').read_bytes())
 seen.append({'step':n,'raw_bytes':len(raw),'sha256':s.w.sha(raw)})
stats=s.audit_all(c,account,observer);c.close();assert sorted(x['step'] for x in seen)==list(range(1,count+1))
print(json.dumps({'all_complete_original_bytes_equal':True,'steps':sorted(seen,key=lambda x:x['step']),'usage':stats}))
'''
    process=subprocess.run([sys.executable,'-B','-c',script,str(HERE),str(out),str(len(observations)),frozen['account']['id']],capture_output=True,text=True,timeout=240,check=True)
    audit=json.loads(process.stdout)
    assert sources=={p.name:w.sha(p.read_bytes()) for p in HERE.glob('*.py')};s.code_check()
    assert engine_sources=={name:w.sha((s.ROOT/name).read_bytes()) for name in engine_sources}
    result={'scope':'ISOLATED_REFERENCE_PERSISTENCE_NOT_MANAGED_APPLICATION','base_head':'8a94e108119e46b5eb8390102b70be09a5a455d0',
        'source_hashes':sources,'engine_sources':engine_sources,'symbols':3,'history_days':500,'persistent_commits':len(observations),'stop_reason':stopped,
        'new_process_full_audit':audit,'last_retry_same_commit_no_rows_changed':repeated,'observations':observations,
        'raw_bytes_total':sum(x['raw_bytes'] for x in observations),'elapsed_seconds':time.monotonic()-started,
        'scene_bytes':preflight(out),'old_reference_contract_unchanged':True,'new_contract':s.CONTRACT,
        'new_task_cap':s.MAX_TASKS,'new_byte_cap':s.MAX_BYTES,'production_changed':False,'managed_daily_runs':0,'real_forward_days':0}
    (out/'result.json').write_text(json.dumps(result,ensure_ascii=False,indent=2)+'\n');print(json.dumps(result),flush=True)


if __name__=='__main__':main()
