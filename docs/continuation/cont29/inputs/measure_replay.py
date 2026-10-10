"""Repeated whole-replay engineering timing, explicitly not local event-risk SLA."""
import sys,json,time,platform,os,statistics
from pathlib import Path
ROOT=Path(__file__).resolve().parents[4];sys.path.insert(0,str(ROOT))
from packages.quant.minute_research import demo_tape,demo_config,demo_account,replay_minute
from datetime import datetime,timedelta
r=demo_tape();base=datetime.fromisoformat(r['events'][0]['bar_start']);original=r['events'][0];rows=[]
# One declared synthetic 120-minute session, no real market data.
for i in range(120):
 start=base+timedelta(minutes=i);end=start+timedelta(minutes=1)
 row={**original,'bar_start':start.isoformat(),'bar_end':end.isoformat(),'bar_finalized_at':end.isoformat(),'source_timestamp':end.isoformat(),'received_at':end.isoformat(),'sequence':i+1,'trade_range':{'start':start.isoformat(),'end':end.isoformat()}}
 rows.append(row)
r['events']=rows;r['calendar']['sessions'][0]['segments'][0]['end']=(base+timedelta(minutes=120)).isoformat()
config=demo_config();account=demo_account();samples=[];digest=None
from apps.api.core import digest as hash_value
for i in range(5):replay_minute(r,config,account)
start=time.monotonic()
while len(samples)<200 or time.monotonic()-start<10:
 tick=time.perf_counter_ns();result=replay_minute(r,config,account);samples.append((time.perf_counter_ns()-tick)/1e6)
 checksum=hash_value(result)
 if digest is None:digest=checksum
 assert checksum==digest
ordered=sorted(samples)
def percentile(p):return ordered[min(len(ordered)-1,int((len(ordered)-1)*p))]
value={'status':'PASS','measurement':'WHOLE_120_EVENT_OFFLINE_REPLAY_MILLISECONDS','samples':len(samples),'duration_seconds':time.monotonic()-start,'warmup_runs':5,'p50_ms':percentile(.5),'p95_ms':percentile(.95),'p99_ms':percentile(.99),'worst_ms':max(samples),'mean_ms':statistics.mean(samples),'events_per_replay':120,'symbols':1,'lookback':config['lookback_bars'],'os':platform.platform(),'python':platform.python_version(),'cpu_count':os.cpu_count(),'machine':platform.machine(),'cpu_model':next((line.split(':',1)[1].strip() for line in Path('/proc/cpuinfo').read_text().splitlines() if line.startswith('model name')),'UNKNOWN'),'result_sha256':digest,'limitations':['Single process synthetic offline repeated workload','Includes input validation and report creation','Not sustained realtime event-to-risk latency acceptance','Excludes market/vendor/network/broker/exchange','No strategy effectiveness conclusion']}
Path(sys.argv[1]).write_text(json.dumps(value,indent=2)+'\n');print(json.dumps(value))
