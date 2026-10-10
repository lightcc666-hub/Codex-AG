"""Actual pre-fix API counterexample in an isolated frozen source copy."""
import argparse,sys,os,tempfile,json,hashlib
from pathlib import Path
p=argparse.ArgumentParser();p.add_argument('--source',required=True);p.add_argument('--output',required=True);a=p.parse_args();root=Path(a.source).resolve();sys.path.insert(0,str(root))
with tempfile.TemporaryDirectory(prefix='cont29-overflow-proof-') as td:
 os.environ['ASHARE_VAR_DIR']=td;os.environ['PYTHONDONTWRITEBYTECODE']='1'
 from apps.api.main import create_app
 from packages.quant.minute_research import demo_tape,TapeInput
 from fastapi.testclient import TestClient
 app=create_app(td);cases=[]
 with TestClient(app,raise_server_exceptions=False) as client:
  for field in ('volume_shares','sequence'):
   tape=demo_tape();tape['events'][-1][field]=10**40
   TapeInput.model_validate(tape)
   response=client.post('/api/v1/minute-snapshots',json=tape,headers={'Authorization':'Bearer '+app.state.tokens['owner'],'Idempotency-Key':'overflow-'+field})
   assert response.status_code==500,(field,response.status_code)
   cases.append({'field':field,'value_magnitude':'10**40','old_validation':'ACCEPTED','actual_http_status':response.status_code})
 value={'status':'DEFECT_REPRODUCED','source_root':str(root),'old_engine_sha256':hashlib.sha256((root/'packages/quant/minute_research.py').read_bytes()).hexdigest(),'old_api_sha256':hashlib.sha256((root/'apps/api/minute_research.py').read_bytes()).hexdigest(),'cases':cases,'credentials_recorded':False,'scope':'Own isolated pre-fix source, synthetic input, no external calls'}
 Path(a.output).write_text(json.dumps(value,indent=2)+'\n');print(json.dumps(value))
