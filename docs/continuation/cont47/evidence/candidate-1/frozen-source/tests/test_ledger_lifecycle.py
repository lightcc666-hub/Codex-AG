"""Author smoke goldens for local lifecycle, not market-effectiveness evidence."""
import uuid
from test_portfolio_research import ok,post

DAYS=['2026-10-12','2026-10-13','2026-10-14','2026-10-15','2026-10-16']

def command(client,aid,path,body):
    state=client.get('/api/v1/accounts/'+aid+'/lifecycle')
    assert state.status_code==200,state.text
    return ok(client,path,{'business_key':str(uuid.uuid4()),'expected_head_sha256':state.json()['event_head_sha256'],**body})

def setup(client):
    account=ok(client,'/accounts',{'name':'Lifecycle golden','initial_cash':'20000.00'})
    aid=account['id']
    command(client,aid,'/accounts/'+aid+'/lifecycle-protocol',{'cost_method':'FIFO_CENTS_V1','transport':'LOCAL_ASYNC_SIMULATOR','session_dates':DAYS,'calendar_label':'synthetic','synthetic':True})
    transfer=command(client,aid,'/accounts/'+aid+'/initial-transfers',{'symbol':'SH.600000','quantity':1000,'trade_cost_cny':'10000.00','reference_cost_cny':'10000.00','acquired_session':DAYS[0],'sellable_from_session':DAYS[1],'source_evidence_sha256':'1'*64,'reason':'declared initial synthetic source'})
    return aid,transfer['lot_id']

def test_reference_liability_replay(client):
    aid,lot=setup(client)
    command(client,aid,'/accounts/'+aid+'/reference-compensations',{'lot_id':lot,'delta_reference_cost_cny':'-11000.00','source_evidence_sha256':'2'*64,'reason':'signed reference correction','approval_confirmed':True})
    debt=command(client,aid,'/accounts/'+aid+'/liabilities',{'liability_key':'fee-1','amount_cny':'100.00','source_evidence_sha256':'3'*64,'reason':'confirmed account expense'})
    command(client,aid,'/accounts/'+aid+'/liabilities/'+debt['liability_id']+'/settlements',{'amount_cny':'100.00','reason':'explicit settlement'})
    state=client.get('/api/v1/accounts/'+aid+'/lifecycle').json()
    assert state['cash']=='19900.00' and state['liabilities_cny']=='0.00'
    assert state['positions'][0]['reference_cost_cny']=='-1000.00'
    response=client.get('/api/v1/accounts/'+aid+'/lifecycle/replay')
    assert response.status_code==200,response.text
    assert response.json()['status']=='VERIFIED_HISTORICAL_ACCOUNTING'

def test_partial_fill_unknown_cancel_and_exact_cost(client):
    aid,lot=setup(client)
    order=ok(client,'/accounts/'+aid+'/orders',{'symbol':'SH.600000','side':'SELL','quantity':700,'price':'9.00','trade_date':DAYS[1],'client_order_id':'fixed-sell'})
    assert order['status']=='SUBMIT_PENDING'
    command(client,aid,'/orders/'+order['id']+'/simulator-dispatch',{'outcome':'ACK_LOST'})
    command(client,aid,'/orders/'+order['id']+'/simulator-query',{})
    filled=ok(client,'/orders/'+order['id']+'/fills',{'execution_id':'unique','quantity':600,'price':'9.00','trade_date':DAYS[1]})
    assert filled['fill']['realized_pnl']=='-607.70'
    cancel=ok(client,'/orders/'+order['id']+'/cancel',{})
    assert cancel['status']=='CANCEL_REQUESTED'
    state=client.get('/api/v1/accounts/'+aid+'/lifecycle').json()
    assert state['positions'][0]['frozen_quantity']==100
    command(client,aid,'/orders/'+order['id']+'/simulator-cancel-confirm',{})
    response=client.get('/api/v1/accounts/'+aid+'/lifecycle/replay')
    assert response.status_code==200,response.text
    assert response.json()['account']['cash']=='25392.30'

def test_corporate_action_credit_and_exit_pending(client):
    aid,lot=setup(client)
    action=command(client,aid,'/accounts/'+aid+'/corporate-actions',{'action_key':'bonus','symbol':'SH.600000','record_session':DAYS[1],'credit_session':DAYS[2],'kind':'BONUS_SHARES','share_quantity':20,'source_evidence_sha256':'4'*64,'reason':'synthetic bonus entitlement'})
    command(client,aid,'/accounts/'+aid+'/exit-intents',{'symbol':'SH.600000','session':DAYS[1],'trigger_time':DAYS[1]+'T15:00:00+08:00','reference_price_cny':'9.00','quote_time':DAYS[1]+'T15:00:00+08:00','blocking_reason':'LIMIT_DOWN','reasons':[{'reason_id':'risk','category':'FORCED_RISK','policy_version':'risk-v1','desired_qty':1000,'reason':'declared risk'}]})
    command(client,aid,'/accounts/'+aid+'/corporate-actions/'+action['action_id']+'/credits',{'session':DAYS[2],'reason':'synthetic credit confirmation'})
    response=client.get('/api/v1/accounts/'+aid+'/lifecycle/replay')
    assert response.status_code==200,response.text
    assert response.json()['account']['positions'][0]['quantity']==1020
    assert response.json()['account']['positions'][0]['trade_cost_cny']=='10000.00'


def test_recomputed_anchor_does_not_hide_position_or_unknown_event(client):
    import copy,json
    from fastapi import HTTPException
    import pytest
    from apps.api.core import digest
    from apps.api.ledger_lifecycle_replay import verify_lifecycle_bundle
    aid,_=setup(client)
    envelope=client.get('/api/v1/accounts/'+aid+'/lifecycle/bundle').json()
    changed=copy.deepcopy(envelope['snapshot']);changed['account']['positions'][0]['quantity']+=1
    with pytest.raises(HTTPException):verify_lifecycle_bundle(changed,digest(changed))
    changed=copy.deepcopy(envelope['snapshot']);changed['ledger_events'][-1]['event_type']='UNRECOGNIZED_ECONOMIC_EVENT'
    event=changed['ledger_events'][-1];body={k:v for k,v in event.items() if k not in {'sequence','event_hash'}};body['details']=json.loads(body['details'])
    event['event_hash']=digest(body);changed['event_head_sha256']=event['event_hash'];changed['account']['event_head_sha256']=event['event_hash']
    with pytest.raises(HTTPException):verify_lifecycle_bundle(changed,digest(changed))


def test_confirmed_liability_protects_new_risk_budget(client):
    aid,_=setup(client)
    command(client,aid,'/accounts/'+aid+'/liabilities',{'liability_key':'due','amount_cny':'19000.00','source_evidence_sha256':'a'*64,'reason':'confirmed due account expense'})
    response=post(client,'/accounts/'+aid+'/orders',{'symbol':'SH.600001','side':'BUY','quantity':1000,'price':'10.00','trade_date':DAYS[1]})
    assert response.status_code==409 and 'LIFECYCLE_LIABILITY_CASH_PROTECTED' in response.text
    state=client.get('/api/v1/accounts/'+aid+'/lifecycle').json()
    assert state['available_cash']=='20000.00' and state['available_to_increase_risk_cny']=='1000.00'



def test_replay_rejects_opening_origin_rewrites_before_balance_arithmetic(client):
    from copy import deepcopy
    import json
    import pytest
    from fastapi import HTTPException
    from apps.api.core import digest
    from apps.api.ledger_lifecycle_replay import verify_lifecycle_bundle
    aid,_=setup(client)
    original=client.get('/api/v1/accounts/'+aid+'/lifecycle/bundle').json()['snapshot']
    for mutation in ('duplicate_zero','duplicate_cash','remove','not_first','initial_cash_mismatch','opening_cash_mismatch','opening_frozen','wrong_mode'):
        value=deepcopy(original)
        if mutation.startswith('duplicate'):
            duplicate=deepcopy(value['ledger_events'][0])
            duplicate.update(id='duplicate-open-'+mutation,sequence=value['ledger_events'][-1]['sequence']+1,cash_delta=100 if mutation=='duplicate_cash' else 0)
            value['ledger_events'].append(duplicate)
            if mutation=='duplicate_cash':
                for key in ('cash','available_cash','available_to_increase_risk_cny'):value['account'][key]='20001.00'
        elif mutation=='remove':value['ledger_events'].pop(0)
        elif mutation=='not_first':value['ledger_events'][0],value['ledger_events'][1]=value['ledger_events'][1],value['ledger_events'][0]
        elif mutation=='initial_cash_mismatch':value['account']['initial_cash']='20001.00'
        elif mutation=='opening_cash_mismatch':value['ledger_events'][0]['cash_delta']+=100
        elif mutation=='opening_frozen':value['ledger_events'][0]['frozen_cash_delta']=100
        else:
            event=value['ledger_events'][0];details=json.loads(event['details']);details['environment']='live';event['details']=json.dumps(details)
        previous=''
        for event in value['ledger_events']:
            event['previous_hash']=previous
            payload={k:v for k,v in event.items() if k not in {'sequence','event_hash'}}
            payload['details']=json.loads(payload['details'])
            previous=event['event_hash']=digest(payload)
        value['event_head_sha256']=previous;value['account']['event_head_sha256']=previous
        with pytest.raises(HTTPException) as rejected:verify_lifecycle_bundle(value,digest(value))
        assert rejected.value.detail['code'] in {'LIFECYCLE_OPENING_CARDINALITY','LIFECYCLE_OPENING_IDENTITY'}, mutation


def test_lifecycle_opening_is_first_per_account_not_global_sequence_one(client):
    # Another account legitimately consumes global ledger sequence values first.
    ok(client,'/accounts',{'name':'Earlier account','initial_cash':'1.00'})
    aid,_=setup(client)
    response=client.get('/api/v1/accounts/'+aid+'/lifecycle/bundle')
    assert response.status_code==200,response.text
    assert response.json()['snapshot']['ledger_events'][0]['sequence']>1



def test_compound_exit_partial_cancel_and_rights_credit_monthly_replay(client):
    """Regression for the real browser chain: cancellation then pending exit replay."""
    aid,_=setup(client)
    actions=[]
    for kind,key,amounts in (
        ('BONUS_SHARES','compound-bonus',{'share_quantity':20}),
        ('CASH_DIVIDEND','compound-cash',{'gross_cash_cny':'100.00','tax_cny':'20.00'}),
    ):
        actions.append(command(client,aid,'/accounts/'+aid+'/corporate-actions',{
            'action_key':key,'symbol':'SH.600000','record_session':DAYS[1],
            'credit_session':DAYS[2],'kind':kind,'source_evidence_sha256':'b'*64,
            'reason':'compound synthetic entitlement',**amounts})['action_id'])
    created=command(client,aid,'/accounts/'+aid+'/exit-intents',{
        'symbol':'SH.600000','session':DAYS[1],'trigger_time':DAYS[1]+'T15:00:00+08:00',
        'reference_price_cny':'9.00','quote_time':DAYS[1]+'T15:00:00+08:00',
        'blocking_reason':None,'reasons':[
            {'reason_id':'risk','category':'FORCED_RISK','policy_version':'risk-v1','desired_qty':700,'reason':'risk reduction'},
            {'reason_id':'strategy','category':'STRATEGY_EXIT','policy_version':'exit-v1','desired_qty':1000,'reason':'full exit'},
        ]})
    order_id=created['intent']['payload']['order_ids'][0]
    command(client,aid,'/orders/'+order_id+'/simulator-dispatch',{'outcome':'ACK'})
    ok(client,'/orders/'+order_id+'/fills',{
        'execution_id':'compound-partial','quantity':600,'price':'9.00','trade_date':DAYS[1]})
    ok(client,'/orders/'+order_id+'/cancel',{})
    command(client,aid,'/orders/'+order_id+'/simulator-cancel-confirm',{})
    for action_id in actions:
        command(client,aid,'/accounts/'+aid+'/corporate-actions/'+action_id+'/credits',{
            'session':DAYS[2],'reason':'compound credit confirmed'})
    pending=client.get('/api/v1/accounts/'+aid+'/pending-exits').json()['items'][0]
    assert pending['remaining_qty']==420 and pending['status']=='PENDING'
    response=client.get('/api/v1/accounts/'+aid+'/lifecycle/replay')
    assert response.status_code==200,response.text
    account=response.json()['account']
    assert account['cash']=='25472.30' and account['receivables_cny']=='0.00' and account['liabilities_cny']=='0.00'
    assert account['positions'][0]['quantity']==420 and account['positions'][0]['trade_cost_cny']=='4000.00'
    report=command(client,aid,'/accounts/'+aid+'/monthly-reports',{
        'month':DAYS[2][:7],'as_of':DAYS[2],'valuations':[
            {'symbol':'SH.600000','price_cny':'9.00','valuation_time':DAYS[2]+'T15:00:00+08:00','status':'DECLARED_CURRENT'}],
        'source_evidence_sha256':'c'*64,'synthetic':True})
    assert report['snapshot']['valuation']['net_asset_value_cny']=='29252.30'
