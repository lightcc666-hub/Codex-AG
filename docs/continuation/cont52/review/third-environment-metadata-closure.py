"""Snapshot this round's metadata and supplemental retained files, never originals."""
from pathlib import Path
import os,sys,json,shutil,stat,hashlib,datetime,subprocess
ROOT=Path('/workspace/Codex-AG'); BASE=ROOT/'docs/continuation/cont52'; WORK=Path('/workspace'); RUN=WORK/'cont52-third-runs'; OUT=WORK/'cont52-third-preserved'
name=sys.argv[1]; assert name in {'metadata-closure','final-metadata-closure'}
snapshot=RUN/name; snapshot.mkdir()
files=[]
for directory in ['planning','review']:
 files += [p for p in (BASE/directory).iterdir() if p.is_file() and ('third' in p.name or p.name in {'CHECKPOINT-before-third-environment.md','acceptance-before-third-environment.md'})]
files += [BASE/'CHECKPOINT.md',BASE/'review/acceptance.md',ROOT/'apps/web/tsconfig.tsbuildinfo',BASE/'evidence/harness/__pycache__/common.cpython-312.pyc',ROOT/'.venv',WORK/'cont52-verification.lock',WORK/'cont52-package-export.lock']
files=sorted(set(files)); assert all(p.exists() or p.is_symlink() for p in files)
def info(p):
 s=p.lstat();j={'mode':stat.S_IMODE(s.st_mode),'uid':s.st_uid,'gid':s.st_gid,'mtime_ns':s.st_mtime_ns}
 if p.is_symlink():j.update(kind='symlink',target=os.readlink(p))
 elif p.is_file():j.update(kind='file',size=s.st_size,sha256=hashlib.sha256(p.read_bytes()).hexdigest())
 else:j.update(kind='directory')
 return j
mapping=[]
for p in files:
 dest=snapshot/p.relative_to(WORK);dest.parent.mkdir(parents=True,exist_ok=True);before=info(p);shutil.copy2(p,dest,follow_symlinks=False);assert info(dest)==before and info(p)==before
 mapping.append({'source':str(p),'snapshot':str(dest.relative_to(snapshot)),**before})
# Include empty parent directory objects missing from disjoint phase archives.
dirs={RUN,RUN/'candidate-third',RUN/'harness-selftest'}
for p in files:
 dirs.update(x for x in p.parents if x.is_relative_to(WORK) and x!=WORK)
for p in sorted(dirs,key=lambda x:len(x.parts),reverse=True):
 dest=snapshot/p.relative_to(WORK);dest.mkdir(parents=True,exist_ok=True);before=info(p);shutil.copystat(p,dest,follow_symlinks=False);assert info(dest)==before
 mapping.append({'source':str(p),'snapshot':str(dest.relative_to(snapshot)),**before})
mapfile=BASE/'planning'/('third-environment-'+name+'-map.json');assert not mapfile.exists()
obj={'at':datetime.datetime.now(datetime.timezone.utc).isoformat(),'status':'SNAPSHOT_VERIFIED','snapshot':str(snapshot),'mapping':mapping,'scope':'All selected original file bytes/metadata/link targets equal snapshot; parent directory metadata included. Control lock files do not preserve live advisory-lock state. Snapshot then fully archived and restored. Later receipts/readback lie beyond cutoff.'}
mapfile.write_text(json.dumps(obj,indent=2)+'\n')
used=sum(json.loads(p.read_text())['archive_bytes'] for p in OUT.glob('*/restore-receipt.json') if p.parent.name!='final-backend');cap=1024**3-used;assert cap>0
command=['/workspace/cont52-venv/bin/python',str(BASE/'evidence/harness-third/preserve.py'),'--budget',str(BASE/'planning/third-environment-budget.json'),'--source',str(snapshot),'--output',str(OUT/name),'--archive-budget-bytes',str(cap),'--execute']
with (OUT/(name+'-supervisor.log')).open('x') as stream:
 result=subprocess.run(command,cwd=ROOT,stdout=stream,stderr=subprocess.STDOUT,env={**os.environ,'PYTHONDONTWRITEBYTECODE':'1'},timeout=600)
assert result.returncode==0
receipt=json.loads((OUT/name/'restore-receipt.json').read_text());assert receipt['status']=='PASS'; print(json.dumps(receipt))
