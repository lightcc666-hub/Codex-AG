"""Offline evidence readback only; no service or browser is launched."""
import json,hashlib,zipfile
from pathlib import Path
root=Path(__file__).resolve().parent
summary={'scope':'two natural timing runs; stopped synthetic v36 fixture copies; no host clock or production data changes','runs':[]}
for name in ['clock-run-1','clock-run-2']:
 out=root/name;obs=json.loads((out/'cont33-queue-clock-observations.json').read_text());t=next(x['at'] for x in obs if x['event']=='synthetic_fault_committed')
 life=json.loads((out/'lifecycle.json').read_text())
 row={'name':name,'exit_code':life[-1]['exit_code'],'elapsed_seconds':life[-1]['elapsed_seconds'],'stopped':life[1]['exit_code']==0,'process_record_removed':life[-2]['process_record_removed'],'events':[]}
 for e in obs:
  if e['event'] in ['request','response','clock_dom','assertion_started','assertion_passed','assertion_or_later_failed']:
   row['events'].append({'event':e['event'],'relative_ms':round(e['at']-t,3),**{k:e[k] for k in ['text','visibility','nodes','rect'] if k in e},**({'status':e['body']['status']} if 'body' in e else {})})
 summary['runs'].append(row)
with zipfile.ZipFile(root/'clock-run-2/clock-trace.zip') as z:
 events=[json.loads(l) for l in z.read('trace.trace').decode().splitlines()]
 assertion=[e for e in events if e.get('callId')=='call@35']
 summary['trace_assertion']=[{k:e[k] for k in ['type','startTime','endTime','time','message','result'] if k in e} for e in assertion]
 snap=next(e['snapshot'] for e in events if e.get('type')=='frame-snapshot' and e['snapshot'].get('snapshotName')=='after@call@35')
 texts=[];large=[]
 def scan(x,parents=()):
  if isinstance(x,str):
   texts.append(x)
   if len(x)>50000:large.append({'characters':len(x),'ancestors':parents[-5:]})
  elif isinstance(x,list):
   for v in x:scan(v,parents+(x[0],) if x and isinstance(x[0],str) else parents)
 scan(snap['html'])
 summary['dom_snapshot']={'total_text_characters':sum(map(len,texts)),'largest_text_characters':max(map(len,texts)),'texts_over_50000_characters':large,'note':'Serialized Playwright DOM snapshot; text count includes markup tag/attribute strings; large text nodes are hidden DETAILS/PRE job JSON.'}
summary['limits']=['Original CONT36 timeout lacked response and DOM telemetry; its root cause remains unproved.','Second run tracing adds serialization overhead; PASS does not certify 12-second user-visible SLA.','No before/after product fix was run; large hidden job JSON is a demonstrated cost source, not yet proven sole cause.','HEAD was v36 but concurrent CONT37 source work was allowed; listed input hashes and served v36 dist identify measured code scope.']
(root/'clock-analysis.json').write_text(json.dumps(summary,ensure_ascii=False,indent=2)+'\n')
print(json.dumps({'runs':[(r['name'],r['exit_code']) for r in summary['runs']],'dom_text_characters':summary['dom_snapshot']['total_text_characters'],'largest_text':summary['dom_snapshot']['largest_text_characters']}))
