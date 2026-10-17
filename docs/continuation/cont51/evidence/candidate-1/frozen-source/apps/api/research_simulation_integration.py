"""Typed reports and cross-package historical evidence; no current authority replay."""
from __future__ import annotations
import json
from fastapi import APIRouter, Request, HTTPException
from pydantic import Field
from .core import account_coordinator, db, digest
from . import ledger as l, research_simulation_bindings as b
from . import research_simulation_replay as replay
from . import ledger_monthly_reports as monthly
from . import research_campaign as campaign

router=APIRouter()
SCHEMA='research-simulation-integration-v1'


def campaign_reference(binding):
    source=binding['source_evidence']['source']
    if binding['source']['family']!='COMPARISON':return None
    return source['content']['config'].get('campaign')


def _campaign_bundle(var,binding):
    reference=campaign_reference(binding)
    if reference is None:
        return {'applicability':'NOT_APPLICABLE','reason':'SOURCE_MANIFEST_HAS_NO_CAMPAIGN_BINDING','bundle':None}
    snapshot=campaign._snapshot(var,reference['campaign_id'])
    return {'applicability':'REQUIRED_BY_SOURCE_MANIFEST','reason':'FIXED_CAMPAIGN_ALL_MEMBERS_AND_ATTEMPTS',
            'bundle':{'snapshot':snapshot,'expected_sha256':digest(snapshot),
                      'canonical_snapshot_json':json.dumps(snapshot,ensure_ascii=False,sort_keys=True,separators=(',',':'),allow_nan=False)}}


def _verify_campaign(binding,value):
    reference=campaign_reference(binding)
    if reference is None:
        if value!={'applicability':'NOT_APPLICABLE','reason':'SOURCE_MANIFEST_HAS_NO_CAMPAIGN_BINDING','bundle':None}:
            raise ValueError('CAMPAIGN_APPLICABILITY')
        return
    if value['applicability']!='REQUIRED_BY_SOURCE_MANIFEST' or value['bundle'] is None:raise ValueError('CAMPAIGN_REQUIRED')
    package=value['bundle'];snap=package['snapshot'];result=campaign.verify_snapshot(snap,package['expected_sha256'])
    if result['status']!='VERIFIED_HISTORICAL_ACCOUNTING':raise ValueError('CAMPAIGN_VERIFICATION')
    protocol=snap['protocol']
    if (protocol['owner_id'],protocol['sha256'])!=(reference['campaign_id'],reference['campaign_sha256']):raise ValueError('CAMPAIGN_PROTOCOL_IDENTITY')
    member=next((m for m in snap['summary']['members'] if m['member_id']==reference['member_id']),None)
    source=binding['source'];evidence=binding['source_evidence']
    if member is None or member['family']!='COMPARISON' or member['binding'] is None:raise ValueError('CAMPAIGN_SOURCE_MEMBER')
    if member['binding']['plan_id']!=source['source_id'] or member['binding']['manifest_sha256']!=source['source_sha256'] or member['binding']['manifest']['content']!=evidence['source']['content']:
        raise ValueError('CAMPAIGN_SOURCE_PLAN')
    attempts=[a for a in member['attempts'] if a['job_id']==source['run_id']]
    if len(attempts)!=1 or attempts[0]['status']!='SUCCEEDED' or attempts[0]['token']['run_kind']!='PRIMARY':raise ValueError('CAMPAIGN_SOURCE_RUN')
    reports=[r for r in snap['reports'] if r['member_id']==reference['member_id'] and r['job_id']==source['run_id']]
    if len(reports)!=1:raise ValueError('CAMPAIGN_SOURCE_REPORT')
    actual=reports[0]['report'];expected=evidence['report']
    if any(actual[k]!=expected[k] for k in ('id','kind','content_sha256','content')):raise ValueError('CAMPAIGN_REPORT_SPLICE')


def _monthly_prefixes(binding,current,history):
    aid=binding['account_id'];state=current['snapshot'];events=state['ledger_events']
    if history['account_id']!=aid:raise ValueError('MONTHLY_ACCOUNT_SPLICE')
    for item in history['reports']:
        payload=item['snapshot'];report_state=payload['ledger_bundle']['snapshot'];old=report_state['ledger_events']
        if report_state['account']['id']!=aid or report_state['protocol']!=state['protocol'] or old!=events[:len(old)]:
            raise ValueError('MONTHLY_HISTORY_NOT_CURRENT_ANCESTOR')
        if report_state['account']['last_trade_date'] and payload['as_of']<report_state['account']['last_trade_date']:
            raise ValueError('MONTHLY_CUTOFF')


def report_rows(binding,history):
    source=binding['source'];aid=binding['account_id']
    rows=[{'report_kind':'RESEARCH','id':source['report_id'],'sha256':source['report_sha256'],
           'scope':'FIXED_HISTORICAL_'+source['family']+'_NOT_ACCOUNT_RETURN',
           'href':'/api/v1/accounts/'+aid+'/research-bindings/sim_binding_'+digest(binding)[:32]+'/source-report'}]
    for item in history['reports']:
        payload=item['snapshot']
        rows.append({'report_kind':'ACCOUNT_MONTHLY','id':item['id'],'sha256':item['expected_sha256'],
                     'account_id':aid,'as_of':payload['as_of'],'scope':payload['period']['completeness'],
                     'href':'/api/v1/accounts/'+aid+'/monthly-reports/'+item['id']})
    return rows


def verify_integration_bundle(snapshot,expected_sha256,*,canonical_snapshot_json=None):
    snapshot=replay.canonical_snapshot(snapshot,expected_sha256,canonical_snapshot_json)
    b.bounded(snapshot)
    if digest(snapshot)!=expected_sha256:b.fail('SIMULATION_INTEGRATION_HASH')
    try:
        if snapshot['schema_version']!=SCHEMA or snapshot['current_authority_restored'] is not False:raise ValueError('SCOPE')
        native=snapshot['binding_bundle'];replay.verify_binding_bundle(native['snapshot'],native['expected_sha256'])
        wrapped=native['snapshot']['binding'];binding=wrapped['binding'];current=native['snapshot']['account_bundle']
        if snapshot['binding_id']!=wrapped['binding_id'] or snapshot['account_id']!=binding['account_id'] or snapshot['account_head_sha256']!=current['snapshot']['event_head_sha256']:raise ValueError('TOP_IDENTITY')
        history=snapshot['monthly_history'];monthly.verify_monthly_history(history['snapshot'],history['expected_sha256'])
        _monthly_prefixes(binding,current,history['snapshot'])
        _verify_campaign(binding,snapshot['campaign'])
        expected=report_rows(binding,history['snapshot'])
        if snapshot['reports']!=expected:raise ValueError('REPORT_INDEX_IDENTITY')
        inventory={'monthly_reports':[{k:r[k] for k in ('id','sha256')} for r in expected if r['report_kind']=='ACCOUNT_MONTHLY'],
                   'monthly_observation_head':history['snapshot']['observation_head']}
        if snapshot['inventory']!=inventory:raise ValueError('HISTORY_INVENTORY')
        return {'status':'VERIFIED_HISTORICAL_INTEGRATION','binding_id':snapshot['binding_id'],'account_id':snapshot['account_id'],
                'report_count':len(expected),'campaign_applicability':snapshot['campaign']['applicability'],
                'current_authority_restored':False,'external_qualification':'UNKNOWN','live_enabled':False,
                'limitations':['INDEPENDENT_ANCHOR_REQUIRED_FOR_ORIGIN_AND_EXPORT_COMPLETENESS','NO_CURRENT_PERMISSION_RESTORED','LOCAL_SIM_NOT_FORWARD']}
    except (KeyError,ValueError,TypeError,IndexError,HTTPException) as exc:
        b.fail('SIMULATION_INTEGRATION_SEMANTICS','跨包身份、成员或账户前缀不一致: '+type(exc).__name__)


def build_integration_bundle(c,var,account_id,identifier):
    b.check_schema(c)
    native=replay.build_binding_bundle(c,account_id,identifier);binding=native['snapshot']['binding']['binding']
    history=monthly.build_monthly_history(c,account_id);rows=report_rows(binding,history['snapshot'])
    snapshot={'schema_version':SCHEMA,'account_id':account_id,'binding_id':identifier,
              'account_head_sha256':native['snapshot']['account_bundle']['snapshot']['event_head_sha256'],
              'binding_bundle':native,'monthly_history':history,'campaign':_campaign_bundle(var,binding),'reports':rows,
              'inventory':{'monthly_reports':[{k:r[k] for k in ('id','sha256')} for r in rows if r['report_kind']=='ACCOUNT_MONTHLY'],
                           'monthly_observation_head':history['snapshot']['observation_head']},
              'current_authority_restored':False}
    sha=digest(snapshot);verify_integration_bundle(snapshot,sha)
    return b.bounded({'snapshot':snapshot,'expected_sha256':sha,
                      'canonical_snapshot_json':json.dumps(snapshot,ensure_ascii=False,sort_keys=True,separators=(',',':'),allow_nan=False)})


@router.get('/accounts/{account_id}/research-bindings/{identifier}/reports')
def reports(account_id:str,identifier:str,request:Request):
    with account_coordinator(request.app.state.var_dir),db(request,l.DB_NAME) as c:
        b.check_schema(c);wrapped=b.read_binding(c,account_id,identifier);binding=wrapped['binding']
        history=monthly.build_monthly_history(c,account_id)
        rows=report_rows(binding,history['snapshot'])
        return {'binding_id':identifier,'source':{k:binding['source'][k] for k in ('family','source_id','run_id','report_id','report_sha256')},
                'reports':rows,'account_monthly_status':'AVAILABLE' if history['snapshot']['reports'] else 'ACCOUNT_MONTHLY_UNAVAILABLE',
                'current_eligibility':b.governance.usage_eligibility(request.app.state.var_dir,binding['source']['strategy_version_id']),
                'external_qualification':'UNKNOWN','live_enabled':False}

@router.get('/accounts/{account_id}/research-bindings/{identifier}/source-report')
def source_report(account_id:str,identifier:str,request:Request):
    with db(request,l.DB_NAME) as c:
        b.check_schema(c);wrapped=b.read_binding(c,account_id,identifier)
        return wrapped['binding']['source_evidence']['report']

@router.get('/accounts/{account_id}/research-bindings/{identifier}/integration-bundle')
def bundle(account_id:str,identifier:str,request:Request):
    with account_coordinator(request.app.state.var_dir),db(request,l.DB_NAME) as c:
        return build_integration_bundle(c,request.app.state.var_dir,account_id,identifier)

class VerifyInput(b.Strict):
    snapshot:dict
    expected_sha256:str=Field(pattern=r'^[a-f0-9]{64}$')
    canonical_snapshot_json:str|None=Field(default=None,max_length=b.MAX_BYTES)

@router.post('/research-bindings/integration-verify')
def verify(body:VerifyInput):
    return verify_integration_bundle(body.snapshot,body.expected_sha256,canonical_snapshot_json=body.canonical_snapshot_json)
