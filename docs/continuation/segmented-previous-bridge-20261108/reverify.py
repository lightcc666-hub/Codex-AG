"""Final harness review on retained current-task originals; never open its DB."""
import argparse
import importlib.util
import json
from pathlib import Path
import sys

HERE=Path(__file__).resolve().parent
sys.path.insert(0,str(HERE))
spec=importlib.util.spec_from_file_location('bridge_measure_final',HERE/'measure.py')
t=importlib.util.module_from_spec(spec);spec.loader.exec_module(t)
b=t.b;w=b.w


def main():
    p=argparse.ArgumentParser();p.add_argument('--source',type=Path,required=True);p.add_argument('--output',type=Path,required=True)
    args=p.parse_args();root=Path(t.os.environ['SEGMENTED_RESULT_TEST_ROOT']).resolve()
    source=args.source.resolve();output=args.output.absolute()
    assert source.is_relative_to(root) and output.parent.resolve().is_relative_to(root) and not output.exists()
    files=sorted(path for group in source.glob('output-*') for path in group.iterdir() if path.is_file())
    def identities():return {str(path.relative_to(source)):(path.stat().st_dev,path.stat().st_ino,path.stat().st_size,path.stat().st_mtime_ns,w.sha(path.read_bytes())) for path in files}
    before=identities();initial=json.loads((source/'result.json').read_text())
    # Only harness preflight/tests changed since the 50..60 execution.
    assert w.sha((HERE/'bridge.py').read_bytes())==initial['source_hashes']['bridge.py'];b.code_check()
    binding=w.old.decode((source/'output-60/binding.json').read_bytes())
    audit=t.recheck_chain(source,60,binding['source_sha256'],binding['owner_sha256'])
    reservations=[]
    for n in range(49,61):
        group=source/f'output-{n}';payloads={p.name:p.read_bytes() for p in group.iterdir()}
        reservations.append({'step':n,'payload_and_allocation_bytes':t.reserve_files(source,payloads)})
    assert before==identities()
    output.mkdir(mode=0o700)
    result={'scope':'FINAL_HARNESS_PREFLIGHT_AND_FULL_FILE_AUDIT_ONLY','source_files':len(files),'source_files_unchanged':True,
        'database_opened':False,'engine_reexecuted':False,'bridge_source_unchanged':True,'full_file_audit':audit,
        'file_preflight_on_retained_payloads':reservations,'source_hashes':{p.name:w.sha(p.read_bytes()) for p in HERE.glob('*.py')},
        'managed_daily_runs':0,'real_forward_days':0}
    (output/'result.json').write_text(json.dumps(result,indent=2)+'\n');print(json.dumps(result))


if __name__=='__main__':main()
