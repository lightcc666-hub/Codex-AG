import sys,json,copy,csv,io
sys.path[:0]=['/workspace/Codex-AG-action-pit','/workspace/Codex-AG-action-pit/tests']
import pytest
from test_sample_inspection import fixture
from apps.api.sample_inspection import inspect_sample
from apps.api.core import digest

def alter(v,index,obj):
 v[index]=json.dumps(obj).encode();v[3][['sample_sha256','reference_sha256'][index]]=digest(v[index])

def test_manual_non_synthetic_is_only_declaration():
 v=list(fixture());ref=json.loads(v[1]);ref.update(synthetic=False,provenance='manual_declaration');alter(v,1,ref)
 v[3].update(synthetic=False,permission_assertion='USER_DECLARED_SAMPLE_CHECK_PERMISSION')
 r=inspect_sample(*v)
 assert r['offline_checks_passed'],r
 assert not r['license_authorized'] and r['real_shadow_start']=='BLOCKED'

def test_injected_receipt_rejected():
 v=list(fixture());v[3]['received_at']='2000-01-01T00:00:00Z'
 assert not inspect_sample(*v)['offline_checks_passed']

def test_license_bytes_not_reported():
 v=list(fixture());v[2]=b'SECRET_LICENSE_BODY';v[3]['license_evidence_sha256']=digest(v[2])
 assert 'SECRET_LICENSE_BODY' not in json.dumps(inspect_sample(*v))

def test_csv_actual_path():
 v=list(fixture());rows=json.loads(v[0]);out=io.StringIO();w=csv.DictWriter(out,fieldnames=list(rows[0]));w.writeheader();w.writerows(rows)
 v[0]=out.getvalue().encode();v[3].update(format='csv',sample_sha256=digest(v[0]))
 assert inspect_sample(*v)['offline_checks_passed']

@pytest.mark.parametrize('fault',['reference_dup','nan','empty','future_ref'])
def test_bad_content_rejected(fault):
 v=list(fixture())
 if fault=='reference_dup':
  v[1]=v[1].replace(b'{',b'{"synthetic": false,',1);v[3]['reference_sha256']=digest(v[1])
 elif fault=='nan':
  rows=json.loads(v[0]);rows[0]['close']=float('nan');alter(v,0,rows)
 elif fault=='empty':alter(v,0,[])
 else:
  ref=json.loads(v[1]);ref['calendar'][0]['available_at']='2099-01-01T00:00:00Z';alter(v,1,ref)
 r=inspect_sample(*v);assert not r['offline_checks_passed'] and r['bindings'] is None
