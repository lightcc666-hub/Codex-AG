"""Recheck preserved new-task goldens under final guards; no oracle recompute.

Reads only two complete output JSONs and their newly generated packet evidence,
not the source runtime/database. Creates one NEW private reference test DB.
"""
import argparse
import json
import os
from pathlib import Path
import subprocess
import sys
import time

HERE=Path(__file__).resolve().parent;sys.path.insert(0,str(HERE))
import codec as w
import reference_store as store
from measure import assert_old_previous_limit,state_hash


def files(source):
    selected=[]
    for number in (49,50):
        group=source/f'output-{number}'
        selected += [group/'original.json',group/'binding.json',group/'manifest.json']
        selected += sorted(group.glob('part-*.bin'))
    return selected


def identity(paths):
    values={}
    for p in paths:
        assert not p.is_symlink() and p.is_file() and p.stat().st_size<=w.MAX_RAW_BYTES
        s=p.stat();values[str(p)]={'inode':s.st_ino,'size':s.st_size,'mtime_ns':s.st_mtime_ns,'sha256':w.sha(p.read_bytes())}
    return values


def main():
    parser=argparse.ArgumentParser();parser.add_argument('--source',type=Path,required=True);parser.add_argument('--output',type=Path,required=True)
    args=parser.parse_args();root=Path(os.environ['SEGMENTED_RESULT_TEST_ROOT']).resolve();source=args.source.resolve();out=args.output.absolute()
    assert source.is_relative_to(root) and out.parent.resolve().is_relative_to(root) and not out.exists()
    out.mkdir(mode=0o700);start=time.monotonic();before=identity(files(source));observations=[]
    code_sources={p.name:w.sha(p.read_bytes()) for p in HERE.glob('*.py')}
    c=store.connect(out/'reference.segmented.sqlite',create=True)
    assert c.execute('PRAGMA page_size').fetchone()[0]==4096 and c.execute('PRAGMA max_page_count').fetchone()[0]==4096
    for number in (49,50):
        group=source/f'output-{number}';raw=(group/'original.json').read_bytes();binding=w.old.decode((group/'binding.json').read_bytes())
        value=w.decode(raw);manifest,parts=w.pack(value,binding)
        assert manifest==(group/'manifest.json').read_bytes()
        for i,part in enumerate(parts):assert part==(group/f'part-{i}.bin').read_bytes()
        assert w.reconstruct(manifest,parts,binding)[0]==raw
        store.register_fixture(c,binding);initial=state_hash(c)
        if number==50:
            error=assert_old_previous_limit(raw);assert error['code']=='SHADOW_INPUT_BYTES'
            def broken(stage,c):
                if stage=='after_head_receipt':raise RuntimeError('FINAL_ATOMIC_FAULT')
            try:store.commit(c,manifest,parts,binding,fault=broken)
            except RuntimeError as exc:assert str(exc)=='FINAL_ATOMIC_FAULT'
            else:raise AssertionError('fault did not fire')
            assert state_hash(c)==initial
            def response_lost(stage,c):
                if stage=='after_commit':raise RuntimeError('FINAL_RESPONSE_LOST')
            try:store.commit(c,manifest,parts,binding,fault=response_lost)
            except RuntimeError as exc:assert str(exc)=='FINAL_RESPONSE_LOST'
            else:raise AssertionError('response loss did not fire')
        receipt=store.commit(c,manifest,parts,binding);after=state_hash(c)
        assert store.commit(c,manifest,parts,binding)==receipt and state_hash(c)==after
        restored,r=store.audit(c,binding);assert restored==raw and r==receipt
        script='''import sys
from pathlib import Path
sys.path.insert(0,sys.argv[1]);import codec as w;import reference_store as s
b=w.old.decode(Path(sys.argv[3]).read_bytes());c=s.connect(Path(sys.argv[2])/'reference.segmented.sqlite');raw,_=s.audit(c,b);sys.stdout.buffer.write(raw)
'''
        child=subprocess.run([sys.executable,'-B','-c',script,str(HERE),str(out),str(group/'binding.json')],capture_output=True,timeout=30,check=True)
        assert child.stdout==raw
        observations.append({'oracle_session':number,'bytes':len(raw),'sha256':w.sha(raw),'segments':len(parts),
            'full_bytes_equal':True,'new_process_full_bytes_equal':True,'stored_receipt':receipt,
            'charged_bytes':store.charged(c),'rollback_and_response_loss':number==50})
    assert c.execute('SELECT count(*) FROM commits').fetchone()[0]==2
    assert c.execute('SELECT count(*) FROM ledger').fetchone()[0]==61
    c.close();assert identity(files(source))==before
    assert code_sources=={p.name:w.sha(p.read_bytes()) for p in HERE.glob('*.py')}
    result={'scope':'FINAL_CODE_RECHECK_OF_PRESERVED_SELF_AUTHORED_49_50_GOLDENS',
        'original_oracle_recomputed':False,'source_files_unchanged':len(before),
        'source_runtime_opened':False,'source_database_opened':False,'code_sources':code_sources,
        'page_size':4096,'max_page_count':4096,'old_previous_refusal':'SHADOW_INPUT_BYTES',
        'observations':observations,'new_reference_commits':2,'managed_daily_runs_started':0,
        'production_integrated':False,'real_forward_days':0,'elapsed_seconds':time.monotonic()-start}
    (out/'result.json').write_text(json.dumps(result,indent=2)+'\n');print(json.dumps(result),flush=True)


if __name__=='__main__':main()
