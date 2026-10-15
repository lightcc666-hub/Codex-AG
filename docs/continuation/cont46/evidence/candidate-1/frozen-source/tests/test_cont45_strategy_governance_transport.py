"""Real JS serialization boundary, without changing anchored governance semantics."""
import copy
import hashlib
import json
import subprocess
import pytest
from apps.api import research_strategy_governance as g
from apps.api.core import digest
from test_cont45_strategy_governance import registered,approved


def node_roundtrip(value):
    return json.loads(subprocess.check_output(['node','-e',"let s='';process.stdin.setEncoding('utf8');process.stdin.on('data',v=>s+=v);process.stdin.on('end',()=>process.stdout.write(JSON.stringify(JSON.parse(s))));"],input=json.dumps(value,ensure_ascii=False),text=True,timeout=15))


@pytest.mark.parametrize('family',['WALKFORWARD','COMPARISON'])
def test_actual_source_node_transport_preserves_original_anchor(family,client,app):
    if family=='WALKFORWARD':
        from test_walkforward_portfolio_research import prepare_portfolio_plan
        source=prepare_portfolio_plan(client,app)[0]
    else:
        from test_comparison_research import prepare_comparison
        source=prepare_comparison(client,app)[0]
    body=g.SourceInput(family=family,source_id=source['id']);preview=g.preview_value(app.state.var_dir,body)
    version=g.register_version(app.state.var_dir,g.RegisterInput(**body.model_dump(),expected_source_sha256=preview['source_sha256']),'transport-register','owner')
    export=g.export_strategy_history(app.state.var_dir,version['id']);returned=node_roundtrip(export)
    assert digest(returned['snapshot'])!=export['sha256'] # actual integral floats were normalized by JS
    assert g.verify_strategy_history(returned['snapshot'],export['sha256'])['status']=='REJECTED'
    assert returned['canonical_snapshot_json']==export['canonical_snapshot_json']
    assert hashlib.sha256(returned['canonical_snapshot_json'].encode()).hexdigest()==export['sha256']
    verified=g.verify_strategy_history(returned['snapshot'],export['sha256'],canonical_snapshot_json=returned['canonical_snapshot_json'])
    assert verified['status']=='VERIFIED' and verified['current_eligibility']=='UNKNOWN'
    assert not verified['live_authorized'] and not verified['promotion_authorized']
    response=client.post('/api/v1/research-strategy-versions/verify',json={k:returned[k] for k in ('snapshot','canonical_snapshot_json')}|{'expected_sha256':export['sha256']},headers={'Idempotency-Key':'actual-node-roundtrip-'+family})
    assert response.status_code==200,response.text
    assert response.json()['status']=='VERIFIED'


@pytest.mark.parametrize('mutation',['canonical','mirror','boolean','anchor','nonfinite','oversized','missing_anchor'])
def test_canonical_transport_does_not_weaken_independent_sha_or_mirror_types(registered,mutation):
    var,version,_,_=registered;approved(registered)
    export=g.export_strategy_history(var,version['id']);mirror=copy.deepcopy(export['snapshot']);raw=export['canonical_snapshot_json'];expected=export['sha256']
    if mutation=='canonical':raw=raw.replace('RESEARCH_USE_APPROVED','RETIRED')
    elif mutation=='mirror':mirror['historical_state']='RETIRED'
    elif mutation=='boolean':mirror['events'][0]['content']['sequence']=True # bool must not equal canonical 1
    elif mutation=='anchor':expected='0'*64
    elif mutation=='nonfinite':raw='{"number":NaN}';expected=hashlib.sha256(raw.encode()).hexdigest();mirror={'number':float('nan')}
    elif mutation=='oversized':raw=' '*(g.MAX_BYTES+1)
    elif mutation=='missing_anchor':expected=None
    assert g.verify_strategy_history(mirror,expected,canonical_snapshot_json=raw)['status']=='REJECTED'


def test_original_legacy_snapshot_still_verifies_without_canonical(registered):
    var,version,_,_=registered;approved(registered)
    export=g.export_strategy_history(var,version['id'])
    assert g.verify_strategy_history(export['snapshot'],export['sha256'])['status']=='VERIFIED'
