import sys,json,copy
sys.path[:0]=['/workspace/Codex-AG-action-pit','/workspace/Codex-AG-action-pit/tests']
import pytest
from apps.api.offline_research import research
from apps.api.core import digest
from test_sample_inspection import fixture
PERMISSION='SELF_AUTHORED_SYNTHETIC_RESEARCH'
def run(v=None,config=None,permission=PERMISSION):return research(*(v or fixture()),config or {'name':'independent','strategy':'cash'},permission)

def test_cash_is_exact_and_non_authorizing():
 r=run();assert r['result']['metrics']['final_equity']=='100000.00';assert r['result']['metrics']['trade_count']==0
 assert r['result']==r['cash_baseline']
 assert r['synthetic'] is True and r['live_enabled'] is False and r['effective_forward_days']==0 and r['account_created'] is False and r['published'] is False
 assert r['result_sha256']==digest({k:v for k,v in r.items() if k!='result_sha256'})

@pytest.mark.parametrize('extra',[{'dataset_id':'ds_fake'},{'configuration_version_id':None},{'unknown_knob':1}])
def test_no_silent_config_id_or_unknown_key(extra):
 with pytest.raises(Exception):run(config={'name':'fixture',**extra})

def test_offline_permission_is_not_research_permission():
 with pytest.raises(Exception):run(permission='OFFLINE_SAMPLE_CHECK')

def test_unknown_and_expired_license_reject():
 for key,value in [('permission_assertion','UNKNOWN'),('valid_until','2000-01-01T00:00:00Z')]:
  v=list(fixture());v[3][key]=value
  with pytest.raises(Exception):run(v)

def test_real_input_rejected():
 v=list(fixture());v[3].update(synthetic=False,permission_assertion='USER_DECLARED_SAMPLE_CHECK_PERMISSION')
 with pytest.raises(Exception):run(v)

def test_delayed_information_not_used_for_earlier_signal():
 v=list(fixture());rows=json.loads(v[0]);first=min(r['date'] for r in rows)
 for r in rows:
  if r['date']==first:r['available_at']=first+'T19:00:00+08:00'
 v[0]=json.dumps(rows).encode();v[3]['sample_sha256']=digest(v[0])
 r=run(v,{'name':'delayed','strategy':'equal_weight','lookback':1})
 assert not [p for p in r['result']['predictions'] if p['date']==first]
 assert not [t for t in r['result']['trades'] if t['decision_date']==first]

def test_config_decimal_expansion_bound():
 with pytest.raises(Exception):run(config={'name':'bounded','commission_rate':'1e-200'})
