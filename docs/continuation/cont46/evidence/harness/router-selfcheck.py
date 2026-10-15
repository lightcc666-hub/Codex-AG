"""Harness-only checks. Not product verification; never deletes created samples."""
from pathlib import Path
from collections import namedtuple
import json, os, subprocess, sys, uuid
sys.path.insert(0,'/workspace')
from cont46_temp_plugin import Router, TempPathFactory
root=Path('/tmp')/('cont46-router-selfcheck-'+uuid.uuid4().hex[:10]);root.mkdir()
Space=namedtuple('Space','total used free')
spaces={}
factories=[]
for name in ('a','b'):
    p=root/name;p.mkdir();spaces[p]=[2,3][len(factories)]*1024**3
    factories.append(TempPathFactory(given_basetemp=p,retention_count=3,retention_policy='all',trace=lambda *a:None,basetemp=p,_ispytest=True))
r=Router(*factories,root/'allocations.jsonl',usage=lambda p:Space(9,0,spaces[p]))
p=r.mktemp('one');assert p.parent==root/'b'
spaces[root/'a']=4*1024**3
p2=r.mktemp('one');assert p2.parent==p.parent and p2!=p
p3=r.mktemp('two');assert p3.parent==root/'a'
p4=r.mktemp('fixed',numbered=False)
spaces[root/'b']=5*1024**3
try:r.mktemp('fixed',numbered=False)
except FileExistsError:pass
else:raise AssertionError('non-numbered repeat must fail on original root')
try:r.mktemp('../escape')
except ValueError:pass
else:raise AssertionError('path traversal must fail')
assert factories[0].getbasetemp()==root/'a'
assert factories[0].mktemp.__self__ is factories[0], 'Router must not globally replace methods'
spaces[root/'a']=1
try:r.mktemp('capacity')
except OSError:pass
else:raise AssertionError('reserve must fail closed')
sample=root/'sample_test.py';sample.write_text('''def test_first(tmp_path, tmp_path_factory):
    assert tmp_path.is_dir()
    assert tmp_path_factory.getbasetemp().is_dir()
    (tmp_path / "retained.txt").write_text("keep")

def test_second(tmp_path):
    assert tmp_path.is_dir()
''')
env={**os.environ,'PYTHONPATH':'/workspace','CONT46_SECONDARY_TEMP':str(root/'secondary'), 'CONT46_TEMP_JOURNAL':str(root/'hook-allocations.jsonl')}
cmd=[sys.executable,'-m','pytest','-p','cont46_temp_plugin',str(sample),'-q','--basetemp='+str(root/'primary')]
result=subprocess.run(cmd,env=env,text=True,stdout=subprocess.PIPE,stderr=subprocess.STDOUT)
(root/'pytest.log').write_text(result.stdout)
assert result.returncode==0,result.stdout
records=[json.loads(line) for line in (root/'hook-allocations.jsonl').read_text().splitlines()]
assert len(records)==2 and all(Path(x['path']).is_dir() for x in records)
# Same paths must be rejected without erasing the original samples.
repeat=subprocess.run(cmd,env=env,text=True,stdout=subprocess.PIPE,stderr=subprocess.STDOUT)
(root/'repeat-rejected.log').write_text(repeat.stdout)
assert repeat.returncode!=0
assert all(Path(x['path']).is_dir() for x in records)
print(json.dumps({'status':'PASS_HARNESS_ONLY','root':str(root),'checks':['routing','sticky_basename','numbered_unique','nonnumbered_conflict','traversal','getbasetemp_unchanged','reserve','pytest_fixture_hook','existing_path_rejected_no_deletion'],'pytest_sample_tests':2}))
