"""Closed synthetic scene -> new derived delta archive, never a DB backup.
No source grant or new worker/API run is claimed. Entire original DB unchanged.
"""
from pathlib import Path
import hashlib,json,sqlite3,zlib,sys,time,os,importlib.util
ROOT=Path(__file__).resolve().parents[3];sys.path[:0]=[str(ROOT),str(Path(__file__).parent),str(ROOT/'docs/continuation/stream-audit-20261109')]
import prototype as p
from work_meter import Meter as WorkMeter
from apps.api import shadow_runtime as rt,shadow_segmented_result as seg,shadow_prestate_inputs as archive,shadow_inputs as inputs
from apps.api.shadow_reports import build_period_report,build_shadow_review

EV=Path('/workspace/cont54-runs/daily-delta-20261109');base=json.loads((EV/'baseline.json').read_text());label=sys.argv[1];assert label in ('frames','final','bounded');out=Path(base['temp_root'])/('measure-'+label)/'scene';out.mkdir()
old=Path('/tmp/ag-managed-direct-audit-9wf5x3z4/journey/scene/runtime/business.sqlite');expected='a4b1d7ee64b447a53d297f1508cf8ba01be846142922d5fee9552b41d79ad895'
stat=old.stat();assert hashlib.sha256(old.read_bytes()).hexdigest()==expected and not Path(str(old)+'-wal').exists() and not Path(str(old)+'-shm').exists()
c=sqlite3.connect(old.as_uri()+'?mode=ro&immutable=1',uri=True);c.row_factory=sqlite3.Row;c.execute('BEGIN');rows=c.execute('SELECT * FROM shadow_daily_runs ORDER BY trade_date').fetchall();assert len(rows)==38
s=rt.strategy(c,rows[0]['strategy_id'],hydrate=False);source_records=rt._records(c,s['id']);policy=rt.policy(c,s['report_policy_id']);rebuilt_records=[]
new=p.connect(out/'delta.sqlite');p.create(new);h=(0,p.ZERO);samples=[];total_raw=0;stop=None;start=time.monotonic()
def check_resource():
 w=os.statvfs('/workspace');t=os.statvfs('/tmp');m=int(Path('/sys/fs/cgroup/memory.max').read_text())-int(Path('/sys/fs/cgroup/memory.current').read_text())
 assert w.f_bavail*w.f_frsize>=base['workspace_floor'] and base['tmp_free']-t.f_bavail*t.f_frsize<=base['temp_growth_limit'] and m>=base['memory_headroom_floor']
def report(records,scope):
 kw=dict(strategy_version=s['id'],version_start=s['content']['config']['daily_schedule']['start_date'],expected_sessions=s['content']['scheduled_sessions'],as_of='2026-10-10T08:00:01+00:00')
 return [build_period_report(records,policy,period='DAILY',period_date=scope['day'],**kw),build_shadow_review(records,**kw)]
for number,row in enumerate(rows,1):
 check_resource();docrow=c.execute(f'SELECT d.* FROM {archive.DOCS} d JOIN {archive.BINDINGS} b ON b.account=d.account AND b.doc_sha=d.sha WHERE b.run_id=?',(row['id'],)).fetchone()
 dec=zlib.decompressobj();raw=dec.decompress(docrow['packed'],inputs.MAX_BYTES+1);assert dec.eof and not dec.unused_data and not dec.unconsumed_tail and len(raw)==docrow['raw_bytes'] and p.sha(raw)==docrow['sha'];doc=inputs.decode(raw);result=seg.load(c,s,row);full=seg.encode(result)
 scope={'account':s['account_id'],'strategy':s['id'],'strategy_sha':s['sha'],'run':row['id'],'fence':row['fence'],'day':row['trade_date'],'operation':doc['scope']['operation']}
 sources={x['snapshot_id']:x['snapshot_sha256'] for x in doc['provenance']['observation_references']}
 for k,v in sources.items():
  existing=new.execute('SELECT content_sha FROM governance WHERE source=?',(k,)).fetchone()
  if existing is None:new.execute('INSERT INTO governance VALUES(?,?,0,0)',(k,v))
  else:assert existing[0]==v
 tick=time.monotonic();before=p.capacity(new)
 try:value=p.append(new,scope,h,(doc,result),sources)
 except BaseException as exc:
  stop={'at':number,'type':type(exc).__name__,'detail':getattr(exc,'detail',str(exc)),'head_unchanged':p.head(new,scope)==h,'capacity_unchanged':p.capacity(new)==before};break
 elapsed=time.monotonic()-tick;h=value['head'];meter=p.Meter()
 with p.transaction(new):last=p.audit(new,scope,h,meter=meter)
 assert last[2]==[raw,full];assert last[1][1]['canonical_ledger']==result['canonical_ledger'] and last[1][1]['canonical_fills']==result['canonical_fills']
 rebuilt_records.append({**source_records[number-1],'result':inputs.public_result(last[1][1])})
 actual_report=report(rebuilt_records,scope);expected_report=report(source_records[:number],scope)
 assert p.canonical(actual_report,'result')==p.canonical(expected_report,'result')
 total_raw+=len(raw)+len(full);item={'session':number,'input_bytes':len(raw),'result_bytes':len(full),'canonical_pair_sha':[p.sha(raw),p.sha(full)],'append_seconds':elapsed,'all_ancestor_audit':meter.counts,'capacity':p.capacity(new),'full_pair_bytes_equal':True,'ledger_fills_equal':True,'report_review_bytes_equal':True,'real_days':0};samples.append(item)
 with (out/'samples.jsonl').open('a') as f:f.write(json.dumps(item)+'\n')
 print(json.dumps({'completed':number,'seconds':elapsed,'audit_work':sum(meter.counts[k] for k in ('stored_read','delta_expanded','canonical_rebuilt')),'archive':item['capacity']['charged']}),flush=True)
# New independent audit after closing/reopening only this derived store.
new.close();wm=WorkMeter();probe=wm.connection((out/'delta.sqlite').as_uri()+'?mode=ro');probe.row_factory=sqlite3.Row;probe.execute('BEGIN');bm=p.Meter();tick=time.monotonic()
try:
 with wm.observe():last=p.audit(probe,scope,h,meter=bm)
 assert last is not None
 profile={'status':'PASS','seconds':time.monotonic()-tick,'meter':bm.counts,'work':wm.counts,'result_sha':p.sha(p.canonical(last[1][1],'result'))}
except BaseException as exc:profile={'status':'REFUSED','error':getattr(exc,'detail',str(exc)),'seconds':time.monotonic()-tick,'meter':bm.counts,'work':wm.counts}
probe.close();c.close();assert hashlib.sha256(old.read_bytes()).hexdigest()==expected and old.stat().st_ino==stat.st_ino and old.stat().st_mtime_ns==stat.st_mtime_ns and not Path(str(old)+'-wal').exists() and not Path(str(old)+'-shm').exists()
summary={'completed':len(samples),'target':38,'full60_passed':False,'production_or_api_acceptance':False,'real_days':0,'source_governance':'INJECTED_SYNTHETIC_REGISTRY_NOT_REAL_ADMISSION','old_scene_unchanged':True,'old_scene_sha':expected,'prototype_sha':p.sha(Path(p.__file__).read_bytes()),'total_original_pair_bytes':total_raw,'last':samples[-1] if samples else None,'stop':stop,'reopen_profile':profile,'seconds':time.monotonic()-start,'db_bytes':(out/'delta.sqlite').stat().st_size,'all_daily_reports_equal':bool(samples) and all(x['report_review_bytes_equal'] for x in samples)}
with (EV/('measure-'+label+'.json')).open('x') as f:json.dump(summary,f,indent=2)
print(json.dumps(summary),flush=True)
