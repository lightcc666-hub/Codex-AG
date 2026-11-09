from pathlib import Path
import sys,json,sqlite3,hashlib,time,resource,importlib.util,contextlib
repo=Path('/workspace/Codex-AG-action-pit');sys.path[:0]=[str(repo),str(repo/'docs/continuation/history-witness-20261109'),str(repo/'docs/continuation/stream-audit-20261109')]
import prototype
from work_meter import Meter
from apps.api import shadow_runtime as rt,shadow_prestate_inputs as archive,shadow_parent_chain as chain
from fastapi import HTTPException
mode=sys.argv[1];assert mode in ('control','prototype')
p=Path('/tmp/ag-managed-direct-audit-9wf5x3z4/journey/scene/runtime/business.sqlite');before=hashlib.file_digest(p.open('rb'),'sha256').hexdigest();st=p.stat()
assert before=='a4b1d7ee64b447a53d297f1508cf8ba01be846142922d5fee9552b41d79ad895' and not Path(str(p)+'-wal').exists() and not Path(str(p)+'-shm').exists()
meter=Meter();budgets=[];charges={};init=chain.Budget.__init__;charge=chain.Budget.charge

def init_meter(self):init(self);budgets.append(self)
def charge_meter(self,size=0,refs=0):
 frame=sys._getframe(1);key=Path(frame.f_code.co_filename).name+':'+frame.f_code.co_name
 v=charges.setdefault(key,{'calls':0,'bytes':0,'refs':0});v['calls']+=1;v['bytes']+=size;v['refs']+=refs
 return charge(self,size,refs)
chain.Budget.__init__=init_meter;chain.Budget.charge=charge_meter
with meter.connection(p.as_uri()+'?mode=ro&immutable=1') as c:
 c.row_factory=sqlite3.Row;c.execute('BEGIN');row=c.execute('SELECT * FROM shadow_daily_runs ORDER BY trade_date DESC LIMIT 1').fetchone()
 assert c.execute('SELECT count(*) FROM shadow_daily_runs').fetchone()[0]==38
 meter.counts.clear();start=time.monotonic()
 with prototype.installed() if mode=='prototype' else contextlib.nullcontext():
  try:
   with meter.observe():value=rt.check_history(c,row['account_id'])
  except HTTPException as exc:result={'status':exc.status_code,'detail':exc.detail}
  else:result={'status':'PASS','value':value}
 result['seconds']=time.monotonic()-start
assert before==hashlib.file_digest(p.open('rb'),'sha256').hexdigest() and p.stat().st_ino==st.st_ino and p.stat().st_mtime_ns==st.st_mtime_ns
assert not Path(str(p)+'-wal').exists() and not Path(str(p)+'-shm').exists()
result.update(mode=mode,counts=meter.counts,charges=charges,budgets=[{'bytes':b.bytes,'refs':b.references,'nodes':b.nodes} for b in budgets],rss_peak_kib=resource.getrusage(resource.RUSAGE_SELF).ru_maxrss,source_authority_tested=False,old_db_unchanged=True,real_days=0,prototype_sha=hashlib.sha256((repo/'docs/continuation/history-witness-20261109/prototype.py').read_bytes()).hexdigest())
with Path('/workspace/cont54-runs/history-witness-20261109/'+mode+'38.json').open('x') as f:json.dump(result,f,indent=2)
print(json.dumps(result))
