import json,sqlite3,subprocess,hashlib,datetime
from pathlib import Path
from apps.api import research_strategy_governance as g
from apps.api.core import digest
out={'recorded_at':datetime.datetime.now(datetime.timezone.utc).isoformat(),'services_started':False,'product_source_changed':False,'node_version':subprocess.check_output(['node','--version'],text=True).strip(),'cases':[]}
for family,directory,kind in [('WALKFORWARD','3','wf_plan'),('COMPARISON','2','comparison')]:
 var=Path('/tmp/c45exports')/directory
 with sqlite3.connect((var/'business.sqlite').as_uri()+'?mode=ro',uri=True) as c:
  source_id=c.execute('SELECT id FROM portfolio_objects WHERE kind=?',(kind,)).fetchone()[0]
 preview=g.preview_value(var,g.SourceInput(family=family,source_id=source_id))
 version=g.register_version(var,g.RegisterInput(family=family,source_id=source_id,expected_source_sha256=preview['source_sha256']), 'diagnostic-browser-json-'+family,'owner')
 exported=g.export_strategy_history(var,version['id'])
 raw=json.dumps(exported,ensure_ascii=False,allow_nan=False)
 transported=subprocess.check_output(['node','-e',"let s='';process.stdin.setEncoding('utf8');process.stdin.on('data',v=>s+=v);process.stdin.on('end',()=>process.stdout.write(JSON.stringify(JSON.parse(s))));"],input=raw,text=True)
 returned=json.loads(transported)
 changes=[]
 def compare(a,b,path='snapshot'):
  if isinstance(a,dict):
   for k,v in a.items():compare(v,b[k],path+'.'+k)
  elif isinstance(a,list):
   for i,v in enumerate(a):compare(v,b[i],path+'['+str(i)+']')
  elif type(a) is not type(b):changes.append({'path':path,'before_type':type(a).__name__,'after_type':type(b).__name__,'before_repr':repr(a),'after_repr':repr(b)})
 compare(exported['snapshot'],returned['snapshot'])
 canonical=json.dumps(exported['snapshot'],ensure_ascii=False,sort_keys=True,separators=(',',':'),allow_nan=False)
 canonical_carrier=json.loads(subprocess.check_output(['node','-e',"let s='';process.stdin.on('data',v=>s+=v);process.stdin.on('end',()=>process.stdout.write(JSON.stringify(JSON.parse(s))));"],input=json.dumps({'canonical_snapshot_json':canonical}),text=True))
 restored=json.loads(canonical_carrier['canonical_snapshot_json'])
 case={'family':family,'runtime':str(var),'source_id':source_id,'registered_version_id':version['id'], 'original_sha256':exported['sha256'],'roundtrip_snapshot_sha256':digest(returned['snapshot']),'original_verify':g.verify_strategy_history(exported['snapshot'],exported['sha256']),'node_roundtrip_verify':g.verify_strategy_history(returned['snapshot'],exported['sha256']), 'changed_numeric_types':changes,'canonical_text_preserved':canonical_carrier['canonical_snapshot_json']==canonical,'canonical_restored_sha256':digest(restored),'canonical_restored_verify':g.verify_strategy_history(restored,exported['sha256'])}
 out['cases'].append(case)
 print(f"{family}: original={case['original_verify']['status']}; node-roundtrip={case['node_roundtrip_verify']['status']}; type-changes={len(changes)}; canonical-restored={case['canonical_restored_verify']['status']}")
out['status']='REPRODUCED' if all(c['original_verify']['status']=='VERIFIED' and c['node_roundtrip_verify']['status']=='REJECTED' and c['canonical_restored_verify']['status']=='VERIFIED' for c in out['cases']) else 'INVESTIGATE'
Path('docs/continuation/cont45/evidence/diagnostics/strategy-json-roundtrip.json').write_text(json.dumps(out,ensure_ascii=False,indent=2)+'\n')
