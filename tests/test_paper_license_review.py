"""Self-authored Unicode evidence and actual APIs; no real rights asserted."""
import copy
from datetime import datetime
from concurrent.futures import ThreadPoolExecutor
from decimal import Decimal
import uuid

import pytest

from apps.api import paper_forward as paper, paper_license_review as reviews, data_continuity as paging
from apps.api.core import database
from test_cont50_data_continuity import post, ok, plan_run, accept_all
from test_portfolio_engine import fixture

TEXT = '自制🧪材料，非供应商授权。持有人：测试者。可读取自制日线；可本机存储；可本地虚拟资金演练；期限2025-01-01至2025-01-20。禁止真实来源或交易。'
QUOTES = ['持有人：测试者', '可读取自制日线', '可本机存储', '可本地虚拟资金演练', '期限2025-01-01至2025-01-20']
TOPICS = ['HOLDER', 'MARKET_READ', 'LOCAL_STORAGE', 'LOCAL_PAPER_USE', 'VALIDITY']


def set_clock(monkeypatch, value):
    monkeypatch.setattr(paper, 'clock', lambda:value); monkeypatch.setattr(paging, 'now', lambda:value)


def setup(client, monkeypatch, *, synthetic=True):
    set_clock(monkeypatch, '2025-01-06T18:01:00+08:00')
    _, _, _, rows, ref, rules = fixture('10010.00', ['SH.600000', 'SZ.000001'], ['10.00', '10.00'])
    rows = [r for r in rows if r['date'] <= '2025-01-06']
    for r in rows: r.update(amount=str(Decimal(r['close'])*r['volume']), price_type='raw')
    if not synthetic:  # All bytes still self-authored, only the declaration is adversarial.
        ref.update(synthetic=False, provenance='manual_declaration'); rules['provenance']='USER_DECLARED_UNVERIFIED'
    reference = ok(post(client, '/data/reference-versions', ref))
    source = ok(post(client, '/data/source-versions', {'source_id':'review-test','version':str(uuid.uuid4()),
        'mode':'SYNTHETIC_PAGED' if synthetic else 'MANUAL_FILE', 'source':'fixture://self-authored',
        'license':'synthetic-engineering-only', 'synthetic':synthetic, 'reference_version_id':reference['id'],
        'units':{'volume':'shares','amount':'CNY','price':'CNY_PER_SHARE'}, 'expires_at':'2025-01-20T00:00:00+08:00',
        'license_evidence':{'title':'自制材料，无真实许可','source_reference':'fixture://self-authored',
            'declared_holder':'测试者','declared_uses':'工程测试','text':TEXT,
            'retention_assertion':'USER_DECLARES_RIGHT_TO_STORE_FOR_REVIEW'}}))
    run, content, _ = plan_run(client, source, [rows]); accept_all(client, run, content)
    snap = ok(post(client, f'/data/paged-runs/{run["id"]}/publish')); rule = ok(post(client, '/portfolio-rules', rules))
    spec = {'name':'人工材料审阅测试','source_version_id':source['id'],'warmup_dataset_id':snap['dataset_id'],
        'rules_id':rule['id'],'symbols':['SH.600000','SZ.000001'],'initial_cash':'10010.00','planned_start_date':'2025-01-07',
        'cash_buffer':'0','max_participation':'1','slippage_bps':'0'}
    plan = ok(post(client, '/paper-forward-plans', spec))['plan']
    body = {'assertion':'RECORD_FINDINGS_NOT_AUTHORIZATION','expected_packet_sha256':source['license_evidence_receipt']['packet_sha256'],
        'requested_use':'LOCAL_PAPER_DAILY','valid_from':'2025-01-06T18:00:00+08:00','valid_until':'2025-01-10T18:00:00+08:00',
        'findings':[{'topic':topic,'assessment':'SUPPORTS_REQUESTED_SCOPE','note':'人工测试解释，仅限自制材料。',
            'anchor':{'start':TEXT.index(quote),'end':TEXT.index(quote)+len(quote),'quote':quote}} for topic,quote in zip(TOPICS,QUOTES)]}
    return plan,source,spec,body


def path(plan): return f'/paper-forward-plans/{plan["id"]}/license-reviews'
def listing(client, plan, purpose='LOCAL_PAPER_DAILY'):
    response=client.get('/api/v1'+path(plan),params={'requested_use':purpose});assert response.status_code==200,response.text
    return response.json()['items']
def withdraw(client, plan, record, reason='明确撤回测试审阅'):
    return post(client,path(plan)+'/'+record['id']+'/withdraw',{'expected_review_sha256':record['sha256'],'reason':reason})


def test_bound_findings_scope_and_role_never_authorize(client,app,monkeypatch):
    plan,source,_,body=setup(client,monkeypatch)
    result=ok(post(client,path(plan),body));r=result['record'];current=result['current']
    assert current['document_state']=='READY_FOR_EXTERNAL_VERIFICATION'
    assert current['authorization_status']=='UNVERIFIED' and current['real_shadow_start']=='BLOCKED'
    assert not current['is_admission_token'] and current['effective_forward_days']==0
    assert r['content']['actor_role']=='owner' and r['content']['reviewed_at']=='2025-01-06T18:01:00+08:00'
    assert r['content']['bindings']['packet_sha256']==source['license_evidence_receipt']['packet_sha256']
    assert r['content']['anchor_encoding']=='UNICODE_CODE_POINTS_HALF_OPEN_NO_NORMALIZATION'
    assert 'PURPOSE_OUT_OF_SCOPE' in listing(client,plan,'BROKER_ORDER')[0]['current']['issues']
    assert r['id'] in [x['id'] for x in client.get('/api/v1/paper-forward-plans/'+plan['id']).json()['records']]
    for role in ('viewer','researcher'):
        client.headers['Authorization']='Bearer '+app.state.tokens[role]
        assert len(listing(client,plan))==1
        assert post(client,path(plan),body).status_code==403
        assert withdraw(client,plan,r).status_code==403
    client.headers['Authorization']='Bearer '+app.state.tokens['owner']
    recheck=ok(post(client,f'/paper-forward-plans/{plan["id"]}/checks'))['content']
    assert recheck['status']=='BLOCKED' and any(x['code']=='LICENSE_REVIEW_NOT_CONNECTED' for x in recheck['issues'])


@pytest.mark.parametrize('defect', ['bad_quote','byte_offset','missing_topic','forged_authorization','naive_time','past_source_expiry','wrong_packet'])
def test_reject_bad_scope_evidence_and_privilege_claims(client,monkeypatch,defect):
    plan,_,_,body=setup(client,monkeypatch)
    if defect=='bad_quote':body['findings'][0]['anchor']['quote']='伪造官方已授权'
    if defect=='byte_offset':body['findings'][0]['anchor']['start']=len(TEXT[:TEXT.index(QUOTES[0])].encode('utf-8'))
    if defect=='missing_topic':body['findings'].pop()
    if defect=='forged_authorization':body.update(authorization_status='APPROVED',reviewer_verified=True)
    if defect=='naive_time':body['valid_from']='2025-01-06T18:00:00'
    if defect=='past_source_expiry':body['valid_until']='2025-01-21T00:00:00+08:00'
    if defect=='wrong_packet':body['expected_packet_sha256']='0'*64
    assert post(client,path(plan),body).status_code in (409,422)
    assert listing(client,plan)==[]


@pytest.mark.parametrize('finding,issue', [('UNCLEAR','FINDINGS_NEED_EVIDENCE'),('CONTRADICTS_REQUESTED_SCOPE','FINDINGS_CONTRADICT_SCOPE')])
def test_unknown_and_negative_findings_remain_blocked(client,monkeypatch,finding,issue):
    plan,_,_,body=setup(client,monkeypatch);body['findings'][0]['assessment']=finding
    if finding=='UNCLEAR':body['findings'][0]['anchor']=None
    result=ok(post(client,path(plan),body))
    assert result['current']['document_state']=='BLOCKED' and issue in result['current']['issues']


def test_validity_boundary_source_expiry_and_historical_key(client,monkeypatch):
    plan,_,_,body=setup(client,monkeypatch);key=str(uuid.uuid4())
    body['valid_from']='2025-01-07T00:00:00+08:00'
    result=ok(post(client,path(plan),body,key));assert 'REVIEW_NOT_YET_EFFECTIVE' in result['current']['issues']
    set_clock(monkeypatch,body['valid_from']);assert listing(client,plan)[0]['current']['issues']==[]
    set_clock(monkeypatch,body['valid_until']);assert 'REVIEW_EXPIRED' in listing(client,plan)[0]['current']['issues']
    assert ok(post(client,path(plan),body,key))==result
    set_clock(monkeypatch,'2025-01-20T00:00:00+08:00')
    assert 'SOURCE_EXPIRED' in listing(client,plan)[0]['current']['issues']


def test_source_withdraw_restore_does_not_revive_review(client,monkeypatch):
    plan,source,_,body=setup(client,monkeypatch);ok(post(client,path(plan),body))
    revoked=ok(post(client,f'/data/source-versions/{source["id"]}/withdraw',{'expected_event_id':None,'reason':'测试撤回'}))
    assert 'SOURCE_WITHDRAWN' in listing(client,plan)[0]['current']['issues']
    ok(post(client,f'/data/source-versions/{source["id"]}/restore',{'expected_event_id':revoked['id'],'reason':'测试恢复'}))
    assert 'SOURCE_OR_MATERIAL_CHANGED' in listing(client,plan)[0]['current']['issues']
    assert 'PAPER_LICENSE_PLAN_STALE' in post(client,path(plan),body).text


def test_review_withdrawal_concurrency_cross_plan_and_shared_quota(client,monkeypatch):
    plan,_,spec,body=setup(client,monkeypatch);r=ok(post(client,path(plan),body))['record']
    other=ok(post(client,'/paper-forward-plans',{**spec,'name':'另一准备单'}))['plan']
    assert withdraw(client,other,r).status_code==404
    with ThreadPoolExecutor(max_workers=2) as pool:
        values=list(pool.map(lambda _:ok(withdraw(client,plan,r)),range(2)))
    assert values[0]['id']==values[1]['id'] and sum(v.get('duplicate',False) for v in values)==1
    assert listing(client,plan)[0]['current']['issues']==['REVIEW_WITHDRAWN']
    assert withdraw(client,plan,r,'另一原因').status_code==409
    monkeypatch.setattr(paper,'MAX_RECORDS',6)  # two plans/checks + review + withdrawal
    assert 'PAPER_PREPARATION_CAPACITY' in post(client,path(other),body).text
    assert len(listing(client,plan))==1 and listing(client,other)==[]


def test_material_change_between_check_and_commit_rolls_back(client,app,monkeypatch):
    plan,_,_,body=setup(client,monkeypatch);original=reviews.materials;calls=[]
    def changed(*args):
        source,state,text,bindings=original(*args);calls.append(1)
        if len(calls)>1:bindings={**bindings,'packet_sha256':'f'*64}
        return source,state,text,bindings
    with monkeypatch.context() as m:
        m.setattr(reviews,'materials',changed)
        assert 'PAPER_LICENSE_CHANGED_DURING_REVIEW' in post(client,path(plan),body).text
    assert listing(client,plan)==[]
    original_store=paper.store
    with monkeypatch.context() as m:
        def fail_after_insert(c,kind,content):
            original_store(c,kind,content)
            raise RuntimeError('self-authored transaction fault')
        m.setattr(paper,'store',fail_after_insert)
        assert post(client,path(plan),body).status_code==500
    assert listing(client,plan)==[]
    with database(app.state.var_dir) as c:assert c.execute("SELECT COUNT(*) FROM paper_forward_preparations WHERE kind='LICENSE_REVIEW'").fetchone()[0]==0


def test_real_label_and_complete_review_cannot_open_real_runtime(client,monkeypatch):
    plan,_,_,body=setup(client,monkeypatch,synthetic=False)
    result=ok(post(client,path(plan),body));assert result['current']['authorization_status']=='UNVERIFIED'
    response=post(client,f'/paper-forward-plans/{plan["id"]}/simulations',{'assertion':'SELF_AUTHORED_SYNTHETIC_VIRTUAL_FUNDS_ONLY','end_date':'2025-01-08'})
    assert response.status_code==403 and 'PAPER_VIRTUAL_SYNTHETIC_ONLY' in response.text


@pytest.mark.parametrize('field', ['valid_from','valid_until'])
@pytest.mark.parametrize('representation', ['number','number_string'])
def test_review_deadline_requires_explicit_timezone_text(client,monkeypatch,field,representation):
    plan,_,_,body=setup(client,monkeypatch)
    epoch=int(datetime.fromisoformat(body[field]).timestamp())
    body[field]=epoch if representation=='number' else str(epoch)
    assert post(client,path(plan),body).status_code==422
    assert listing(client,plan)==[]
