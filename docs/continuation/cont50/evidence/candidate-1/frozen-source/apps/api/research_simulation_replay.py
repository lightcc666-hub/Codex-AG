"""Independent historical binding evidence; offline verification grants no authority."""
from __future__ import annotations
import json
import hashlib
from fastapi import APIRouter, Request, HTTPException
from pydantic import Field
from .core import db, digest, account_coordinator
from . import ledger as l
from . import research_simulation_bindings as b
from .ledger_lifecycle_replay import build_lifecycle_bundle, verify_lifecycle_bundle
router=APIRouter()


def canonical_snapshot(snapshot, expected_sha256, canonical_snapshot_json=None):
    """Authenticate original bytes and require an equivalent browser JSON mirror."""
    try:
        b.bounded({'snapshot':snapshot,'expected_sha256':expected_sha256,
                   'canonical_snapshot_json':canonical_snapshot_json})
        if canonical_snapshot_json is None:return snapshot
        if not isinstance(canonical_snapshot_json,str):raise ValueError('CANONICAL_TYPE')
        if hashlib.sha256(canonical_snapshot_json.encode('utf-8')).hexdigest()!=expected_sha256:
            raise ValueError('CANONICAL_ANCHOR')
        def unique_object(pairs):
            result={}
            for key,value in pairs:
                if key in result:raise ValueError('DUPLICATE_JSON_KEY')
                result[key]=value
            return result
        def reject_constant(value):raise ValueError('NONFINITE_JSON')
        restored=json.loads(canonical_snapshot_json,parse_constant=reject_constant,object_pairs_hook=unique_object)
        b.bounded(restored)
        from .unified_replay import transport_equivalent
        if not isinstance(restored,dict) or not transport_equivalent(snapshot,restored):
            raise ValueError('CANONICAL_MIRROR_MISMATCH')
        return restored
    except (ValueError,TypeError,OverflowError,RecursionError,UnicodeError):
        b.fail('SIMULATION_CANONICAL_TRANSPORT','规范JSON、独立摘要或浏览器镜像不一致')


def validate_binding(value):
    b.validate_runtime_identity(value['runtime_identity'])
    if value['schema_version']!=b.SCHEMA or value['mode']!='LOCAL_SIM' or value['mapping_policy']!=b.POLICY:
        raise ValueError('BINDING_PROTOCOL')
    if value['approval_confirmed'] is not True or value['approval_actor']!='authenticated_owner_role':raise ValueError('EXPLICIT_APPROVAL')
    evidence=value['source_evidence'];b.validate_source_evidence(evidence,value['source'])
    baseline=value['account_baseline'];verified=verify_lifecycle_bundle(baseline['snapshot'],baseline['expected_sha256'])
    if verified['status']!='VERIFIED_HISTORICAL_ACCOUNTING':raise ValueError('BASELINE_REPLAY')
    account=baseline['snapshot']['account']
    if account['id']!=value['account_id'] or digest(baseline['snapshot']['protocol'])!=value['protocol_sha256'] or baseline['snapshot']['event_head_sha256']!=value['account_head_sha256']:raise ValueError('BASELINE_IDENTITY')
    if value['execution_session'] not in baseline['snapshot']['protocol']['session_dates']:raise ValueError('BINDING_SESSION')
    if account['last_trade_date'] and account['last_trade_date']>value['execution_session']:raise ValueError('BINDING_PAST_ACCOUNT')
    expected=b.target_items(evidence['target'],evidence['target_inputs']['rules'],value['execution_session'])
    if expected!=value['items'] or b.account_precondition(baseline['snapshot'],evidence['target']['content']['target'])!=value['account_precondition']:raise ValueError('TARGET_PROJECTION')
    qualification=value['historical_qualification']
    history=evidence['strategy_history']['snapshot']
    if qualification['status']!='APPROVED_CURRENT' or qualification['head_sha256']!=history['head_sha256'] or qualification['external_qualification']!='UNKNOWN':raise ValueError('HISTORICAL_QUALIFICATION')


def verify_binding_bundle(snapshot,expected_sha256,*,canonical_snapshot_json=None):
    snapshot=canonical_snapshot(snapshot,expected_sha256,canonical_snapshot_json)
    b.bounded(snapshot)
    if not expected_sha256 or digest(snapshot)!=expected_sha256:b.fail('SIMULATION_BUNDLE_INTEGRITY')
    try:
        if snapshot['schema_version']!=b.SCHEMA or snapshot['current_authority_restored'] is not False:raise ValueError('SCOPE')
        wrapped=snapshot['binding'];value=wrapped['binding'];identifier=wrapped['binding_id']
        if digest(value)!=wrapped['binding_sha256'] or identifier!='sim_binding_'+wrapped['binding_sha256'][:32]:raise ValueError('BINDING_HASH')
        validate_binding(value)
        commands=snapshot['commands'];registered=[];applied={}
        seen_keys=set()
        for row in commands:
            request=json.loads(row['request_json']);response=json.loads(row['response_json']);body=request['body'];operation=request['operation']
            if row['account_id']!=value['account_id'] or row['business_key']!=body['business_key'] or row['business_key'] in seen_keys or digest(request)!=row['request_sha256'] or response['binding_id']!=identifier or row['operation']!=operation.split(':')[0]:raise ValueError('COMMAND_IDENTITY')
            seen_keys.add(row['business_key'])
            if operation=='REGISTER':
                parsed=b.RegisterInput.model_validate(body).model_dump(mode='json')
                preview={k:v for k,v in value.items() if k not in {'approval_actor','approval_confirmed','created_at'}}
                if parsed!=body or body['source']!=value['source'] or body['execution_session']!=value['execution_session'] or body['expected_head_sha256']!=value['account_head_sha256'] or body['expected_preview_sha256']!=digest(preview) or response!=wrapped or row['created_at']!=value['created_at']:raise ValueError('REGISTER_COMMAND')
                registered.append(row)
            elif operation=='APPLY:'+identifier:
                if b.ApplyInput.model_validate(body).model_dump(mode='json')!=body or response['application_id'] in applied:raise ValueError('APPLY_COMMAND')
                applied[response['application_id']]=(row,body,response)
            else:raise ValueError('COMMAND_OPERATION')
        if len(registered)!=1:raise ValueError('REGISTER_COMMAND_COVERAGE')
        current=snapshot['account_bundle'];verified=verify_lifecycle_bundle(current['snapshot'],current['expected_sha256'])
        if verified['status']!='VERIFIED_HISTORICAL_ACCOUNTING':raise ValueError('CURRENT_REPLAY')
        state=current['snapshot'];baseline=value['account_baseline']['snapshot'];old=baseline['ledger_events'];events=state['ledger_events']
        if state['account']['id']!=value['account_id'] or state['protocol']!=baseline['protocol'] or events[:len(old)]!=old:raise ValueError('CURRENT_ANCESTRY')
        orders={o['id']:o for o in state['orders']};items={i['target_item_id']:i for i in value['items']}
        applications=snapshot['applications'];seen_items=set();seen_orders=set()
        accepted={e['order_id']:idx for idx,e in enumerate(events) if e['event_type']=='ORDER_ACCEPTED'}
        ordered=sorted(applications,key=lambda r:accepted.get(r['order_id'],-1))
        prior=[]
        for app in ordered:
            item=items[app['target_item_id']];oid=app['order_id'];order=orders[oid]
            command,body,response=applied[app['id']]
            if app['request_sha256']!=digest(body) or app['created_at']!=command['created_at'] or app['created_at']!=order['created_at'] or body['target_item_id']!=app['target_item_id']:raise ValueError('APPLICATION_COMMAND_BINDING')
            if app['binding_id']!=identifier or app['target_item_id'] in seen_items or oid in seen_orders:raise ValueError('DUPLICATE_CONSUMPTION')
            if app['id']!='sim_application_'+digest({'binding':identifier,'item':app['target_item_id']})[:32]:raise ValueError('APPLICATION_ID')
            if accepted[oid]<len(old):raise ValueError('ORDER_PRECEDES_BINDING')
            client='sim_'+digest({'binding':identifier,'item':app['target_item_id']})[:40]
            expected={'account_id':value['account_id'],'client_order_id':client,'symbol':item['symbol'],'side':item['side'],
                      'quantity':item['quantity'],'price':l.cents(item['reference_price_cny']),'trade_date':value['execution_session']}
            if any(order[k]!=v for k,v in expected.items()):raise ValueError('APPLICATION_ORDER')
            before_event=events[accepted[oid]-1]
            if body['expected_head_sha256']!=before_event['event_hash']:raise ValueError('APPLICATION_COMMAND_HEAD')
            pending=events[accepted[oid]+1]
            if pending['event_type']!='SIMULATOR_ORDER_PENDING' or pending['order_id']!=oid:raise ValueError('APPLICATION_PENDING_EVENT')
            initial={**order,'status':'SUBMIT_PENDING','filled_quantity':0,'filled_notional':0,'commission':0,'stamp_tax':0,
                     'reserved_cash':l.cents(item['reference_price_cny'])*item['quantity']+l.fee(l.cents(item['reference_price_cny'])*item['quantity']) if item['side']=='BUY' else 0,'updated_at':order['created_at']}
            wanted={'application_id':app['id'],'binding_id':identifier,'target_item_id':app['target_item_id'],'order':l.serialize_order(initial),'account_head_sha256':pending['event_hash']}
            if response!=wanted:raise ValueError('APPLICATION_RESPONSE')
            prefix={**state,'ledger_events':events[:accepted[oid]]}
            b.validate_successor(value,prefix,prior)
            seen_items.add(app['target_item_id']);seen_orders.add(oid);prior.append(app)
        if set(applied)!={a['id'] for a in applications}:raise ValueError('APPLICATION_COMMAND_COVERAGE')
        # A removed application cannot be hidden behind a correctly replayed account.
        clients={'sim_'+digest({'binding':identifier,'item':iid})[:40] for iid in items}
        if {o['id'] for o in orders.values() if o['client_order_id'] in clients}!=seen_orders:raise ValueError('MISSING_CONSUMPTION')
        return {'status':'VERIFIED_HISTORICAL_BINDING','binding_id':identifier,'account_id':value['account_id'],
                'application_count':len(applications),'current_authority_restored':False,'external_qualification':'UNKNOWN',
                'limitations':['LOCAL_SIM_NOT_FORWARD','HISTORICAL_SOURCE_NOT_CURRENT_PERMISSION','NO_CAUSAL_EFFECT_OR_PROMOTION']}
    except (KeyError,ValueError,TypeError,IndexError,OverflowError,HTTPException) as exc:
        b.fail('SIMULATION_BUNDLE_SEMANTICS','绑定证据的目标、账户或消费语义不一致: '+type(exc).__name__)


def build_binding_bundle(c,account_id,identifier):
    wrapped=b.read_binding(c,account_id,identifier)
    snapshot={'schema_version':b.SCHEMA,'binding':wrapped,'applications':b.applications(c,identifier),
              'account_bundle':build_lifecycle_bundle(c,account_id),'commands':b.binding_commands(c,account_id,identifier),'current_authority_restored':False}
    sha=digest(snapshot);verify_binding_bundle(snapshot,sha)
    return b.bounded({'snapshot':snapshot,'expected_sha256':sha,
                      'canonical_snapshot_json':json.dumps(snapshot,ensure_ascii=False,sort_keys=True,separators=(',',':'),allow_nan=False)})

class VerifyInput(b.Strict):
    snapshot:dict
    expected_sha256:str=Field(pattern=r'^[a-f0-9]{64}$')
    canonical_snapshot_json:str|None=Field(default=None,max_length=b.MAX_BYTES)

@router.get('/accounts/{account_id}/research-bindings/{identifier}/bundle')
def bundle(account_id:str,identifier:str,request:Request):
    with account_coordinator(request.app.state.var_dir),db(request,l.DB_NAME) as c:
        return build_binding_bundle(c,account_id,identifier)

@router.post('/research-bindings/verify')
def verify(body:VerifyInput):
    return verify_binding_bundle(body.snapshot,body.expected_sha256,canonical_snapshot_json=body.canonical_snapshot_json)
