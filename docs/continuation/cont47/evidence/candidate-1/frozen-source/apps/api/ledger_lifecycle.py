"""Declared local account lifecycle; no market connection or broker authority."""
from __future__ import annotations
import json
from datetime import datetime
from decimal import Decimal, ROUND_HALF_UP
from fastapi import APIRouter, Request, HTTPException
from fastapi.routing import APIRoute
from .core import database, db, digest, now, uid, require_running, account_coordinator
from . import ledger as l

class AuditedLifecycleRoute(APIRoute):
    def get_route_handler(self):
        original=super().get_route_handler()
        async def handler(request):
            if request.method!='POST':return await original(request)
            body=await request.json()
            try:
                response=await original(request)
            except (ValueError,TypeError,KeyError) as exc:
                record_command_attempt(request,body,422,{'code':'LIFECYCLE_INPUT_INVALID'})
                raise HTTPException(422,{'code':'LIFECYCLE_INPUT_INVALID','message':'命令字段或类型不合法'}) from exc
            except HTTPException as exc:
                record_command_attempt(request,body,exc.status_code,exc.detail)
                raise
            except Exception:
                record_command_attempt(request,body,500,{'code':'INTERNAL_ERROR'})
                raise
            record_command_attempt(request,body,response.status_code,{'code':'COMMAND_ACCEPTED'})
            return response
        return handler


def record_command_attempt(request,body,status,detail):
    var=request.app.state.var_dir
    with account_coordinator(var),database(var,l.DB_NAME) as c:
        if not has_schema(c):return
        account_id=request.path_params.get('account_id')
        if account_id is None and request.path_params.get('order_id'):
            row=c.execute('SELECT account_id FROM orders WHERE id=?',(request.path_params['order_id'],)).fetchone()
            account_id=row[0] if row else None
        if account_id is None or not c.execute('SELECT 1 FROM accounts WHERE id=?',(account_id,)).fetchone():return
        previous=c.execute('SELECT sequence,sha256 FROM ledger_command_attempts WHERE account_id=? ORDER BY sequence DESC LIMIT 1',(account_id,)).fetchone()
        value={'account_id':account_id,'sequence':previous[0]+1 if previous else 1,'previous_sha256':previous[1] if previous else None,
               'request_sha256':digest({'path':request.url.path,'body':body}),'path':request.url.path,'http_status':status,
               'outcome_code':detail.get('code','DOMAIN_REJECTED') if isinstance(detail,dict) else 'DOMAIN_REJECTED',
               'authenticated_role':getattr(request.state,'actor',None),'economic_head_sha256':head(c,account_id),'recorded_at':now()}
        c.execute('INSERT INTO ledger_command_attempts VALUES(?,?,?,?)',(account_id,value['sequence'],json.dumps(value),digest(value)))

router=APIRouter(route_class=AuditedLifecycleRoute)
SCHEMA='ledger-lifecycle-v1'
ACTIVE={'SUBMIT_PENDING','UNKNOWN','ACCEPTED','PARTIALLY_FILLED','CANCEL_REQUESTED'}
TABLES=('ledger_lot_origins','ledger_reference_adjustments','ledger_obligations','ledger_exit_intents','ledger_simulator_orders','ledger_account_restrictions')


def fail(code,message='本地账户生命周期校验失败',status=409): l.fail(code,message,status)
def signed(value):
    if not isinstance(value,str): fail('LIFECYCLE_AMOUNT','金额须十进制字符串',422)
    try: n=Decimal(value)
    except Exception: fail('LIFECYCLE_AMOUNT',status=422)
    if not n.is_finite() or abs(n)>Decimal('1000000000000') or n!=n.quantize(Decimal('.01')): fail('LIFECYCLE_AMOUNT',status=422)
    return int(n*100)
def head(c,account_id):
    row=c.execute('SELECT event_hash FROM ledger_events WHERE account_id=? ORDER BY sequence DESC LIMIT 1',(account_id,)).fetchone()
    return row[0] if row else ''
def has_schema(c): return bool(c.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='ledger_account_protocols'").fetchone())
def protocol(c,account_id,required=False):
    if not has_schema(c):
        if required: fail('LEDGER_LIFECYCLE_MIGRATION_REQUIRED')
        return None
    row=c.execute('SELECT * FROM ledger_account_protocols WHERE account_id=?',(account_id,)).fetchone()
    if row:
        value=json.loads(row['payload'])
        if digest(value)!=row['sha256']: fail('LIFECYCLE_PROTOCOL_INTEGRITY')
        return value
    if required: fail('LIFECYCLE_PROTOCOL_REQUIRED')
    return None

def session(c,account_id,day):
    p=protocol(c,account_id,True)
    if day not in p['session_dates']: fail('LIFECYCLE_SESSION','日期不在固定合成会话协议')
    l.ensure_date(l.account_row(c,account_id),day)
    return p

def _fields(body,required,optional=()):
    public={'business_key','expected_head_sha256'}
    if set(body)-(set(required)|set(optional)|public) or set(required)-set(body): fail('LIFECYCLE_FIELDS',status=422)

def _start(c,account_id,body,operation,request,required=True):
    if getattr(request.state,'actor',None)!='owner': fail('LIFECYCLE_OWNER_REQUIRED',status=403)
    if not has_schema(c): fail('LEDGER_LIFECYCLE_MIGRATION_REQUIRED')
    l.account_row(c,account_id)
    if required: protocol(c,account_id,True)
    key=body.get('business_key'); anchor=body.get('expected_head_sha256')
    if not isinstance(key,str) or not key.strip() or len(key)>128 or not isinstance(anchor,str) or len(anchor)!=64: fail('LIFECYCLE_COMMAND_IDENTITY',status=422)
    value={'operation':operation,'body':body}; checksum=digest(value)
    old=c.execute('SELECT * FROM ledger_lifecycle_requests WHERE account_id=? AND business_key=?',(account_id,key)).fetchone()
    if old:
        if old['request_sha256']!=checksum: fail('LIFECYCLE_IDEMPOTENCY_CONFLICT')
        return json.loads(old['response_json'])
    if head(c,account_id)!=anchor: fail('LIFECYCLE_HEAD_CHANGED')
    return None

def _finish(c,account_id,body,operation,response):
    value={**response,'business_session':l.account_row(c,account_id)['last_trade_date'],'account_id':account_id,'simulation':True,'live_authorized':False,'event_head_sha256':head(c,account_id)}
    c.execute('INSERT INTO ledger_lifecycle_requests VALUES(?,?,?,?)',(account_id,body['business_key'],digest({'operation':operation,'body':body}),json.dumps(value,ensure_ascii=False)))
    return value

def source(body):
    value=body.get('source_evidence_sha256')
    if not isinstance(value,str) or len(value)!=64 or any(x not in '0123456789abcdef' for x in value): fail('LIFECYCLE_EVIDENCE_REQUIRED',status=422)
    if not isinstance(body.get('reason'),str) or len(body['reason'].strip())<3: fail('LIFECYCLE_REASON_REQUIRED',status=422)
    return {'sha256':value,'authority':'USER_DECLARED'}

def restriction(c,account_id,reason,key,active):
    c.execute('INSERT INTO ledger_account_restrictions VALUES(?,?,?,?) ON CONFLICT(account_id,reason,source_id) DO UPDATE SET status=excluded.status',(account_id,reason,key,'ACTIVE' if active else 'RESOLVED'))

def validate_resume(c):
    if not has_schema(c): return {'validated':True,'scope':'LEGACY_LEDGER'}
    if c.execute("SELECT 1 FROM ledger_account_restrictions WHERE status='ACTIVE'").fetchone(): fail('LIFECYCLE_RESTRICTION_ACTIVE','账户仍有独立未解决限制')
    if c.execute("SELECT 1 FROM orders WHERE status='UNKNOWN'").fetchone(): fail('LIFECYCLE_ORDER_UNKNOWN')
    for row in c.execute('SELECT account_id FROM ledger_account_protocols'):
        protocol(c,row[0],True)
    return {'validated':True,'scope':'LOCAL_SIMULATOR_ONLY'}

def assert_order_allowed(c,account_id,day):
    if not protocol(c,account_id): return
    session(c,account_id,day)
    if c.execute("SELECT 1 FROM ledger_account_restrictions WHERE account_id=? AND status='ACTIVE'",(account_id,)).fetchone(): fail('LIFECYCLE_RESTRICTION_ACTIVE')

def assert_buy_budget(c,account_id,symbol,reserved):
    if not protocol(c,account_id):return
    account=l.account_row(c,account_id)
    debt=c.execute("SELECT COALESCE(SUM(remaining),0) FROM ledger_obligations WHERE account_id=? AND kind IN ('CONFIRMED_EXPENSE','TAX_WITHHOLDING')",(account_id,)).fetchone()[0]
    if reserved>max(0,account['cash']-account['frozen_cash']-debt):fail('LIFECYCLE_LIABILITY_CASH_PROTECTED')
    if c.execute("SELECT 1 FROM ledger_exit_intents WHERE account_id=? AND symbol=? AND status!='COMPLETED'",(account_id,symbol)).fetchone():fail('LIFECYCLE_PENDING_EXIT_NO_REENTRY')


def _origin(c,lot_id,account_id,kind,key,payload):
    c.execute('INSERT INTO ledger_lot_origins VALUES(?,?,?,?,?,?)',(lot_id,account_id,kind,key,json.dumps(payload),digest(payload)))
    c.execute('INSERT INTO ledger_reference_adjustments VALUES(?,?)',(lot_id,payload.get('reference_adjustment_cents',0)))

def sellable_from(c,lot,day):
    if not protocol(c,lot['account_id']): return lot['buy_date']<day
    p=protocol(c,lot['account_id']); origin=c.execute('SELECT payload FROM ledger_lot_origins WHERE lot_id=?',(lot['id'],)).fetchone()
    value=json.loads(origin[0]) if origin else {}
    if value.get('sellable_from_session'): return day>=value['sellable_from_session']
    return lot['buy_date']<day and day in p['session_dates']

def capture(c,account_id):
    data={}
    for name in TABLES:
        if name=='ledger_reference_adjustments': rows=c.execute('SELECT r.* FROM ledger_reference_adjustments r JOIN lots l ON l.id=r.lot_id WHERE l.account_id=? ORDER BY r.lot_id',(account_id,))
        else: rows=c.execute('SELECT * FROM '+name+' WHERE account_id=? ORDER BY rowid',(account_id,))
        data[name]=[dict(r) for r in rows]
    data['lots']=[dict(r) for r in c.execute('SELECT * FROM lots WHERE account_id=? ORDER BY id',(account_id,))]
    return data

def event(c,account_id,kind,body,*,quantity_delta=0,cash_delta=0,symbol=None,day=None,order_id=None,details=None):
    if day is None:
        p=protocol(c,account_id,True)
        day=l.account_row(c,account_id)['last_trade_date'] or p['session_dates'][0]
    session(c,account_id,day)
    c.execute('UPDATE accounts SET last_trade_date=? WHERE id=?',(day,account_id))
    l.event(c,account_id,kind,order_id=order_id,symbol=symbol,trade_date=day,quantity_delta=quantity_delta,cash_delta=cash_delta,
            details={'command':body,'actor':'owner','source_authority':'USER_DECLARED_SYNTHETIC',**(details or {}),'lifecycle_state':capture(c,account_id)})

def account_view(c,account_id):
    p=protocol(c,account_id,True); account=l.snapshot(c,account_id)
    obligations=[dict(r) for r in c.execute('SELECT * FROM ledger_obligations WHERE account_id=? ORDER BY id',(account_id,))]
    unsettled=[{'symbol':json.loads(r['payload'])['symbol'],'quantity':r['remaining'],'source_id':r['id']} for r in obligations if r['kind']=='BONUS_SHARES' and r['remaining']]
    adjustments={r['lot_id']:r['remaining_cents'] for r in c.execute('SELECT r.* FROM ledger_reference_adjustments r JOIN lots l ON l.id=r.lot_id WHERE l.account_id=?',(account_id,))}
    for position in account['positions']:
        adjustment=sum(adjustments.get(lot['id'],0) for lot in position['lots'])
        position.update(trade_cost_cny=position['cost'],reference_cost_cny=l.money(l.cents(position['cost'])+adjustment),unsettled_quantity=sum(r['quantity'] for r in unsettled if r['symbol']==position['symbol']),market_value_cny=None)
    cash=sum(r['remaining'] for r in obligations if r['kind']=='CASH_DIVIDEND')
    debt=sum(r['remaining'] for r in obligations if r['kind'] in {'CONFIRMED_EXPENSE','TAX_WITHHOLDING'})
    account.update(protocol=p,available_to_increase_risk_cny=l.money(max(0,l.cents(account['available_cash'])-debt)),receivables_cny=l.money(cash),liabilities_cny=l.money(debt),unsettled_positions=unsettled,
        reference_cost_cny=l.money(sum(signed(x['reference_cost_cny']) for x in account['positions'])),market_value_cny=None,nav_cny=None,
        restrictions=[dict(r) for r in c.execute('SELECT * FROM ledger_account_restrictions WHERE account_id=? ORDER BY reason,source_id',(account_id,))],
        event_head_sha256=head(c,account_id),mode='LOCAL_ASYNC_SIMULATOR',live_authorized=False)
    return account

@router.post('/accounts/{account_id}/lifecycle-protocol',status_code=201)
def register_protocol(account_id:str,body:dict,request:Request):
    _fields(body,{'cost_method','transport','session_dates','calendar_label','synthetic'})
    var=request.app.state.var_dir
    with account_coordinator(var),db(request,l.DB_NAME) as c:
        old=_start(c,account_id,body,'PROTOCOL',request,False)
        if old is not None:return old
        require_running(var)
        if protocol(c,account_id):fail('LIFECYCLE_PROTOCOL_FROZEN')
        days=body['session_dates']
        if not isinstance(days,list) or not 1<=len(days)<=2000 or days!=sorted(set(days)):fail('LIFECYCLE_CALENDAR',status=422)
        from datetime import date
        if any(not isinstance(day,str) or str(date.fromisoformat(day))!=day for day in days):fail('LIFECYCLE_CALENDAR',status=422)
        if body['cost_method']!='FIFO_CENTS_V1' or body['transport']!='LOCAL_ASYNC_SIMULATOR' or body['synthetic'] is not True:fail('LIFECYCLE_PROTOCOL_UNSUPPORTED',status=422)
        if c.execute("SELECT 1 FROM orders WHERE account_id=? AND status NOT IN ('FILLED','CANCELLED')",(account_id,)).fetchone():fail('LIFECYCLE_ACTIVE_ORDERS')
        value={k:v for k,v in body.items() if k not in {'business_key','expected_head_sha256'}}
        value.update(account_id=account_id,registered_at=now(),source_authority='USER_DECLARED_SYNTHETIC',baseline=capture(c,account_id),baseline_head=head(c,account_id))
        c.execute('INSERT INTO ledger_account_protocols VALUES(?,?,?)',(account_id,json.dumps(value),digest(value)))
        event(c,account_id,'LIFECYCLE_PROTOCOL',body)
        return _finish(c,account_id,body,'PROTOCOL',{'protocol':value})

@router.get('/accounts/{account_id}/lifecycle')
def detail(account_id:str,request:Request):
    with db(request,l.DB_NAME) as c:
        if not protocol(c,account_id):
            return {**l.snapshot(c,account_id),'protocol':None,'status':'UNREGISTERED','event_head_sha256':head(c,account_id),'live_authorized':False}
        return account_view(c,account_id)

@router.post('/accounts/{account_id}/initial-transfers',status_code=201)
def initial_transfer(account_id:str,body:dict,request:Request):
    _fields(body,{'symbol','quantity','trade_cost_cny','reference_cost_cny','acquired_session','sellable_from_session','source_evidence_sha256','reason'})
    var=request.app.state.var_dir
    with account_coordinator(var),db(request,l.DB_NAME) as c:
        old=_start(c,account_id,body,'INITIAL_TRANSFER',request)
        if old is not None:return old
        require_running(var); evidence=source(body)
        if c.execute('SELECT 1 FROM orders WHERE account_id=?',(account_id,)).fetchone() or c.execute('SELECT 1 FROM ledger_obligations WHERE account_id=?',(account_id,)).fetchone() or c.execute('SELECT 1 FROM ledger_exit_intents WHERE account_id=?',(account_id,)).fetchone():fail('LIFECYCLE_INITIAL_WINDOW_CLOSED')
        p=protocol(c,account_id,True);day=body['acquired_session'];sell=body['sellable_from_session']
        if day not in p['session_dates'] or sell not in p['session_dates'] or sell<day:fail('LIFECYCLE_TRANSFER_SESSION')
        qty=body['quantity']
        if type(qty)is not int or not 0<qty<=100000000:fail('LIFECYCLE_QUANTITY',status=422)
        symbol=l.canonical_symbol(body['symbol']);cost=l.cents(body['trade_cost_cny']);ref=signed(body['reference_cost_cny']);identifier=uid('lot')
        c.execute('INSERT INTO lots VALUES(?,?,?,?,?,?,?,?)',(identifier,account_id,symbol,day,qty,cost,None,now()))
        _origin(c,identifier,account_id,'INITIAL_TRANSFER',body['business_key'],{'source_evidence':evidence,'sellable_from_session':sell,'original_quantity':qty,'trade_cost_cents':cost,'reference_adjustment_cents':ref-cost})
        c.execute('UPDATE accounts SET last_trade_date=? WHERE id=?',(day,account_id))
        event(c,account_id,'INITIAL_TRANSFER',body,quantity_delta=qty,symbol=symbol,day=day,details={'lot_id':identifier})
        return _finish(c,account_id,body,'INITIAL_TRANSFER',{'lot_id':identifier})

@router.post('/accounts/{account_id}/reference-compensations',status_code=201)
def compensation(account_id:str,body:dict,request:Request):
    _fields(body,{'lot_id','delta_reference_cost_cny','source_evidence_sha256','reason','approval_confirmed'}, {'reverses_event_id'})
    var=request.app.state.var_dir
    with account_coordinator(var),db(request,l.DB_NAME) as c:
        old=_start(c,account_id,body,'REFERENCE_COMPENSATION',request)
        if old is not None:return old
        evidence=source(body)
        if body['approval_confirmed'] is not True:fail('LIFECYCLE_APPROVAL_REQUIRED',status=422)
        lot=c.execute('SELECT * FROM lots WHERE id=? AND account_id=?',(body['lot_id'],account_id)).fetchone()
        if not lot or lot['quantity']<=0:fail('LIFECYCLE_LOT_NOT_OPEN')
        delta=signed(body['delta_reference_cost_cny'])
        if body.get('reverses_event_id'):
            prior=c.execute('SELECT * FROM ledger_events WHERE id=? AND account_id=?',(body['reverses_event_id'],account_id)).fetchone()
            if not prior or prior['event_type']!='REFERENCE_COMPENSATION':fail('LIFECYCLE_REVERSAL_IDENTITY')
            value=json.loads(prior['details'])
            if value['command']['lot_id']!=lot['id'] or signed(value['command']['delta_reference_cost_cny'])!=-delta or value['lot_quantity_at_approval']!=lot['quantity']:fail('LIFECYCLE_REVERSAL_IDENTITY')
            if any(json.loads(r[0]).get('command',{}).get('reverses_event_id')==prior['id'] for r in c.execute("SELECT details FROM ledger_events WHERE account_id=? AND event_type='REFERENCE_COMPENSATION'",(account_id,))):fail('LIFECYCLE_REVERSAL_DUPLICATE')
        existing=c.execute('SELECT remaining_cents FROM ledger_reference_adjustments WHERE lot_id=?',(lot['id'],)).fetchone()[0]
        if abs(existing+delta)>l.MAX_CENTS:fail('LIFECYCLE_REFERENCE_LIMIT',status=422)
        c.execute('UPDATE ledger_reference_adjustments SET remaining_cents=remaining_cents+? WHERE lot_id=?',(delta,lot['id']))
        event(c,account_id,'REFERENCE_COMPENSATION',body,symbol=lot['symbol'],details={'approval_actor':'authenticated_owner_role','source_evidence':evidence,'lot_quantity_at_approval':lot['quantity']})
        return _finish(c,account_id,body,'REFERENCE_COMPENSATION',{'lot_id':lot['id'],'reference_delta_cny':l.money(delta)})

@router.post('/accounts/{account_id}/liabilities',status_code=201)
def liability(account_id:str,body:dict,request:Request):
    _fields(body,{'liability_key','amount_cny','source_evidence_sha256','reason'})
    var=request.app.state.var_dir
    with account_coordinator(var),db(request,l.DB_NAME) as c:
        old=_start(c,account_id,body,'LIABILITY_CONFIRMED',request)
        if old is not None:return old
        source(body);amount=l.cents(body['amount_cny'],positive=True);identifier=uid('obl')
        if c.execute('SELECT 1 FROM ledger_obligations WHERE account_id=? AND source_key=?',(account_id,body['liability_key'])).fetchone():fail('LIFECYCLE_SOURCE_DUPLICATE')
        c.execute('INSERT INTO ledger_obligations VALUES(?,?,?,?,?,?,?,?)',(identifier,account_id,'CONFIRMED_EXPENSE',body['liability_key'],amount,amount,'OPEN',json.dumps(body)))
        event(c,account_id,'LIABILITY_CONFIRMED',body,details={'liability_id':identifier})
        return _finish(c,account_id,body,'LIABILITY_CONFIRMED',{'liability_id':identifier})


def _liability_change(account_id,identifier,body,request,reverse):
    _fields(body,{'amount_cny','reason'})
    var=request.app.state.var_dir;operation='LIABILITY_REVERSED' if reverse else 'LIABILITY_SETTLED'
    with account_coordinator(var),db(request,l.DB_NAME) as c:
        old=_start(c,account_id,body,operation+':'+identifier,request)
        if old is not None:return old
        row=c.execute("SELECT * FROM ledger_obligations WHERE id=? AND account_id=? AND kind='CONFIRMED_EXPENSE'",(identifier,account_id)).fetchone()
        amount=l.cents(body['amount_cny'],positive=True)
        if row is None or amount>row['remaining']:fail('LIFECYCLE_OBLIGATION_BALANCE')
        account=l.account_row(c,account_id)
        if not reverse and amount>account['cash']-account['frozen_cash']:fail('INSUFFICIENT_CASH')
        if not reverse:c.execute('UPDATE accounts SET cash=cash-? WHERE id=?',(amount,account_id))
        remaining=row['remaining']-amount
        c.execute('UPDATE ledger_obligations SET remaining=?,status=? WHERE id=?',(remaining,'OPEN' if remaining else 'CLOSED',identifier))
        event(c,account_id,operation,body,cash_delta=0 if reverse else -amount,details={'liability_id':identifier})
        return _finish(c,account_id,body,operation+':'+identifier,{'liability_id':identifier,'remaining_cny':l.money(remaining)})

@router.post('/accounts/{account_id}/liabilities/{identifier}/settlements')
def settle(account_id:str,identifier:str,body:dict,request:Request):return _liability_change(account_id,identifier,body,request,False)
@router.post('/accounts/{account_id}/liabilities/{identifier}/reversals')
def reverse(account_id:str,identifier:str,body:dict,request:Request):return _liability_change(account_id,identifier,body,request,True)

@router.post('/accounts/{account_id}/corporate-actions',status_code=201)
def corporate_action(account_id:str,body:dict,request:Request):
    _fields(body,{'action_key','symbol','record_session','credit_session','kind','source_evidence_sha256','reason'}, {'gross_cash_cny','tax_cny','share_quantity'})
    var=request.app.state.var_dir
    with account_coordinator(var),db(request,l.DB_NAME) as c:
        old=_start(c,account_id,body,'CORPORATE_ACTION',request)
        if old is not None:return old
        source(body);p=session(c,account_id,body['record_session']);symbol=l.canonical_symbol(body['symbol'])
        if body['credit_session'] not in p['session_dates'] or body['credit_session']<=body['record_session']:fail('LIFECYCLE_ACTION_SESSION')
        if c.execute('SELECT 1 FROM ledger_obligations WHERE account_id=? AND source_key=?',(account_id,body['action_key'])).fetchone():fail('LIFECYCLE_SOURCE_DUPLICATE')
        qty=c.execute('SELECT COALESCE(SUM(quantity),0) FROM lots WHERE account_id=? AND symbol=?',(account_id,symbol)).fetchone()[0]
        if qty<=0:fail('LIFECYCLE_ACTION_NO_HOLDING')
        payload={**body,'symbol':symbol,'beneficiary_quantity':qty};identifier=uid('action')
        if body['kind']=='CASH_DIVIDEND':
            if 'share_quantity'in body or 'gross_cash_cny'not in body or 'tax_cny'not in body:fail('LIFECYCLE_ACTION_FIELDS',status=422)
            amount=l.cents(body['gross_cash_cny'],positive=True);tax=l.cents(body['tax_cny'])
            if tax>amount:fail('LIFECYCLE_ACTION_TAX',status=422)
            rows=[(identifier,'CASH_DIVIDEND',amount),(identifier+'_tax','TAX_WITHHOLDING',tax)]
        elif body['kind']=='BONUS_SHARES':
            amount=body.get('share_quantity')
            if 'gross_cash_cny'in body or 'tax_cny'in body or type(amount)is not int or not 0<amount<=100000000:fail('LIFECYCLE_ACTION_FIELDS',status=422)
            rows=[(identifier,'BONUS_SHARES',amount)]
        else:fail('LIFECYCLE_ACTION_KIND',status=422)
        for rid,kind,amount in rows:
            c.execute('INSERT INTO ledger_obligations VALUES(?,?,?,?,?,?,?,?)',(rid,account_id,kind,body['action_key'],amount,amount,'OPEN',json.dumps(payload)))
        c.execute('UPDATE accounts SET last_trade_date=? WHERE id=?',(body['record_session'],account_id))
        event(c,account_id,'CORPORATE_ACTION_RECORDED',body,symbol=symbol,day=body['record_session'],details={'action_id':identifier,'beneficiary_quantity':qty})
        return _finish(c,account_id,body,'CORPORATE_ACTION',{'action_id':identifier})

@router.post('/accounts/{account_id}/corporate-actions/{identifier}/credits')
def credit_action(account_id:str,identifier:str,body:dict,request:Request):
    _fields(body,{'session','reason'})
    var=request.app.state.var_dir
    with account_coordinator(var),db(request,l.DB_NAME) as c:
        old=_start(c,account_id,body,'ACTION_CREDIT:'+identifier,request)
        if old is not None:return old
        session(c,account_id,body['session'])
        row=c.execute('SELECT * FROM ledger_obligations WHERE id=? AND account_id=?',(identifier,account_id)).fetchone()
        if row is None or row['kind'] not in {'CASH_DIVIDEND','BONUS_SHARES'} or row['status']!='OPEN':fail('LIFECYCLE_ACTION_NOT_OPEN')
        payload=json.loads(row['payload']);symbol=payload['symbol']
        if body['session']<payload['credit_session']:fail('LIFECYCLE_ACTION_NOT_DUE')
        cash=quantity=0;details={'action_id':identifier}
        if row['kind']=='CASH_DIVIDEND':
            tax=c.execute('SELECT * FROM ledger_obligations WHERE id=?',(identifier+'_tax',)).fetchone()
            cash=row['remaining']-tax['remaining']
            c.execute("UPDATE ledger_obligations SET remaining=0,status='CLOSED' WHERE id=?",(tax['id'],))
            c.execute('UPDATE accounts SET cash=cash+? WHERE id=?',(cash,account_id))
        else:
            quantity=row['remaining'];lot=uid('lot')
            c.execute('INSERT INTO lots VALUES(?,?,?,?,?,?,?,?)',(lot,account_id,symbol,body['session'],quantity,0,None,now()))
            _origin(c,lot,account_id,'BONUS_CREDIT',identifier,{'sellable_from_session':body['session'],'reference_adjustment_cents':0,'action':payload,'original_quantity':quantity,'trade_cost_cents':0})
            details['lot_id']=lot
        c.execute("UPDATE ledger_obligations SET remaining=0,status='CLOSED' WHERE id=?",(identifier,))
        c.execute('UPDATE accounts SET last_trade_date=? WHERE id=?',(body['session'],account_id))
        refresh_intents(c,account_id)
        event(c,account_id,'CORPORATE_ACTION_CREDITED',body,cash_delta=cash,quantity_delta=quantity,symbol=symbol,day=body['session'],details=details)
        return _finish(c,account_id,body,'ACTION_CREDIT:'+identifier,{'action_id':identifier})


def after_order(c,account_id,order_id):
    if not protocol(c,account_id):return
    c.execute("UPDATE orders SET status='SUBMIT_PENDING' WHERE id=?",(order_id,))
    c.execute('INSERT INTO ledger_simulator_orders VALUES(?,?,?,?,?)',(order_id,account_id,'NOT_SENT','PENDING','{}'))
    event(c,account_id,'SIMULATOR_ORDER_PENDING',{},order_id=order_id)


def before_fill(c,order):
    if not protocol(c,order['account_id']):return None
    remote=c.execute('SELECT * FROM ledger_simulator_orders WHERE order_id=?',(order['id'],)).fetchone()
    if remote is None or remote['remote_status'] not in {'ACCEPTED','PARTIALLY_FILLED'}:fail('LIFECYCLE_REMOTE_NOT_FILLABLE')
    return {'lots':{r['id']:dict(r) for r in c.execute('SELECT * FROM lots WHERE account_id=?',(order['account_id'],))},
            'adjustments':{r['lot_id']:r['remaining_cents'] for r in c.execute('SELECT r.* FROM ledger_reference_adjustments r JOIN lots l ON l.id=r.lot_id WHERE l.account_id=?',(order['account_id'],))},'order_status':order['status']}


def after_fill(c,order,fill_id,before):
    if before is None:
        if has_schema(c) and order['side']=='BUY':
            lot=c.execute('SELECT * FROM lots WHERE fill_id=?',(fill_id,)).fetchone()
            _origin(c,lot['id'],order['account_id'],'FILL',fill_id,{'fill_id':fill_id,'cost_authority':'ORIGINAL_SIMULATED_FILL','original_quantity':lot['quantity'],'trade_cost_cents':lot['cost']})
        return
    account_id=order['account_id']; fresh=l.order_row(c,order['id'])
    if order['side']=='BUY':
        lot=c.execute('SELECT * FROM lots WHERE fill_id=?',(fill_id,)).fetchone()
        _origin(c,lot['id'],account_id,'FILL',fill_id,{'fill_id':fill_id,'cost_authority':'ORIGINAL_SIMULATED_FILL','original_quantity':lot['quantity'],'trade_cost_cents':lot['cost']})
    else:
        for lot in c.execute('SELECT * FROM lots WHERE account_id=?',(account_id,)).fetchall():
            previous=before['lots'].get(lot['id'])
            if previous and previous['quantity']>lot['quantity']:
                adjustment=before['adjustments'].get(lot['id'],0);taken=previous['quantity']-lot['quantity']
                consumed=adjustment if taken==previous['quantity'] else int((Decimal(adjustment)*taken/previous['quantity']).quantize(Decimal('1'),rounding=ROUND_HALF_UP))
                c.execute('UPDATE ledger_reference_adjustments SET remaining_cents=remaining_cents-? WHERE lot_id=?',(consumed,lot['id']))
    remote='FILLED' if fresh['status']=='FILLED' else 'PARTIALLY_FILLED'
    c.execute('UPDATE ledger_simulator_orders SET remote_status=? WHERE order_id=?',(remote,order['id']))
    if fresh['status']!='FILLED' and before['order_status'] in {'CANCEL_REQUESTED','UNKNOWN'}:
        c.execute('UPDATE orders SET status=? WHERE id=?',(before['order_status'],order['id']))
    if fresh['status']=='FILLED':restriction(c,account_id,'ORDER_OUTCOME_UNKNOWN',order['id'],False)
    refresh_intents(c,account_id)
    event(c,account_id,'LIFECYCLE_FILL_APPLIED',{},order_id=order['id'],details={'fill_id':fill_id,'before':before})


def request_cancel(c,order):
    if not protocol(c,order['account_id']):return False
    if order['status'] in {'CANCELLED','FILLED'}:return True
    if order['status']=='SUBMIT_PENDING':
        # A never dispatched local command has a known no-external-effect cancellation.
        return False
    if order['status']!='CANCEL_REQUESTED':
        c.execute("UPDATE orders SET status='CANCEL_REQUESTED',updated_at=? WHERE id=?",(now(),order['id']))
        event(c,order['account_id'],'SIMULATOR_CANCEL_REQUESTED',{},order_id=order['id'])
    return True


def after_cancel(c,order):
    if not protocol(c,order['account_id']):return
    c.execute("UPDATE ledger_simulator_orders SET remote_status='CANCELLED',dispatch_state='CANCEL_CONFIRMED' WHERE order_id=?",(order['id'],))
    restriction(c,order['account_id'],'ORDER_OUTCOME_UNKNOWN',order['id'],False)
    refresh_intents(c,order['account_id'])
    event(c,order['account_id'],'SIMULATOR_CANCEL_CONFIRMED',{},order_id=order['id'])


def _transport(order_id,body,request,action):
    _fields(body,{'outcome'} if action=='DISPATCH' else set())
    var=request.app.state.var_dir
    with account_coordinator(var),db(request,l.DB_NAME) as c:
        order=l.order_row(c,order_id);account_id=order['account_id']
        operation='TRANSPORT_'+action+':'+order_id
        old=_start(c,account_id,body,operation,request)
        if old is not None:return old
        remote=c.execute('SELECT * FROM ledger_simulator_orders WHERE order_id=?',(order_id,)).fetchone()
        if not remote:fail('LIFECYCLE_NOT_ASYNC_ORDER')
        if action=='DISPATCH':
            require_running(var);assert_order_allowed(c,account_id,order['trade_date'])
            if order['status']!='SUBMIT_PENDING' or remote['remote_status']!='NOT_SENT':fail('LIFECYCLE_ALREADY_DISPATCHED')
            if body['outcome'] not in {'ACK','ACK_LOST','REJECT'}:fail('LIFECYCLE_TRANSPORT_OUTCOME',status=422)
            if body['outcome']=='REJECT':
                # Explicit local rejection confirms no venue liability; reuse known cancellation accounting.
                l.cancel_order(order_id,request)
            else:
                state='UNKNOWN' if body['outcome']=='ACK_LOST' else 'ACCEPTED'
                c.execute('UPDATE orders SET status=?,updated_at=? WHERE id=?',(state,now(),order_id))
                c.execute("UPDATE ledger_simulator_orders SET remote_status='ACCEPTED',dispatch_state=? WHERE order_id=?",(body['outcome'],order_id))
                restriction(c,account_id,'ORDER_OUTCOME_UNKNOWN',order_id,state=='UNKNOWN')
        elif action=='QUERY':
            state=remote['remote_status']
            if state=='NOT_SENT':fail('LIFECYCLE_NOT_DISPATCHED')
            if order['status']=='UNKNOWN':
                c.execute('UPDATE orders SET status=?,updated_at=? WHERE id=?',(state,now(),order_id))
                restriction(c,account_id,'ORDER_OUTCOME_UNKNOWN',order_id,False)
        else:
            if order['status'] not in {'CANCEL_REQUESTED','CANCELLED','FILLED'}:fail('LIFECYCLE_CANCEL_NOT_REQUESTED')
            if order['status']=='CANCEL_REQUESTED':
                remaining=order['quantity']-order['filled_quantity']
                c.execute('DELETE FROM lot_reservations WHERE order_id=?',(order_id,))
                c.execute('UPDATE accounts SET frozen_cash=frozen_cash-? WHERE id=?',(order['reserved_cash'],account_id))
                c.execute("UPDATE orders SET status='CANCELLED',reserved_cash=0,updated_at=? WHERE id=?",(now(),order_id))
                l.event(c,account_id,'CANCEL_CONFIRMED',order_id=order_id,symbol=order['symbol'],trade_date=l.account_row(c,account_id)['last_trade_date'],frozen_cash_delta=-order['reserved_cash'],frozen_quantity_delta=-remaining if order['side']=='SELL' else 0,
                        details={'source':'LOCAL_ASYNC_SIMULATOR','confirmed_remote':True})
                after_cancel(c,order)
        event(c,account_id,'SIMULATOR_'+action,body,order_id=order_id)
        return _finish(c,account_id,body,operation,{'order':l.serialize_order(l.order_row(c,order_id))})

@router.post('/orders/{order_id}/simulator-dispatch')
def dispatch(order_id:str,body:dict,request:Request):return _transport(order_id,body,request,'DISPATCH')
@router.post('/orders/{order_id}/simulator-query')
def query(order_id:str,body:dict,request:Request):return _transport(order_id,body,request,'QUERY')
@router.post('/orders/{order_id}/simulator-cancel-confirm')
def cancel_confirm(order_id:str,body:dict,request:Request):return _transport(order_id,body,request,'CANCEL_CONFIRM')


def refresh_intents(c,account_id):
    for row in c.execute("SELECT * FROM ledger_exit_intents WHERE account_id=? AND status!='COMPLETED'",(account_id,)).fetchall():
        payload=json.loads(row['payload'])
        held=c.execute('SELECT COALESCE(SUM(quantity),0) FROM lots WHERE account_id=? AND symbol=?',(account_id,row['symbol'])).fetchone()[0]
        pending=sum(r['remaining'] for r in c.execute("SELECT * FROM ledger_obligations WHERE account_id=? AND kind='BONUS_SHARES'",(account_id,)) if json.loads(r['payload'])['symbol']==row['symbol'])
        filled=sum(c.execute('SELECT COALESCE(SUM(filled_quantity),0) FROM orders WHERE id=?',(identifier,)).fetchone()[0] for identifier in payload.get('order_ids',[]))
        remaining=min(held,max(0,payload['target_qty']-filled))
        if payload['full_exit']:remaining=held
        state='COMPLETED' if remaining==0 and pending==0 else 'PENDING'
        c.execute('UPDATE ledger_exit_intents SET status=?,remaining_qty=? WHERE id=?',(state,remaining,row['id']))


def _intent_view(c,row):
    payload=json.loads(row['payload']);p=protocol(c,row['account_id'],True)
    held=next((x for x in l.positions(c,row['account_id'],row['last_evaluated_session']) if x['symbol']==row['symbol']),None)
    reserved=sum(c.execute("SELECT COALESCE(quantity-filled_quantity,0) FROM orders WHERE id=? AND status NOT IN ('FILLED','CANCELLED')",(identifier,)).fetchone()[0] if c.execute('SELECT 1 FROM orders WHERE id=?',(identifier,)).fetchone() and c.execute("SELECT 1 FROM orders WHERE id=? AND status NOT IN ('FILLED','CANCELLED')",(identifier,)).fetchone() else 0 for identifier in payload.get('order_ids',[]))
    eligible=min(row['remaining_qty'],held['sellable_quantity'] if held else 0)
    return {**dict(row),'payload':payload,'desired_qty':payload['target_qty'],'eligible_qty':eligible,'blocked_qty':max(0,row['remaining_qty']-eligible),
            'reserved_qty':reserved,'filled_qty':sum(c.execute('SELECT filled_quantity FROM orders WHERE id=?',(identifier,)).fetchone()[0] for identifier in payload.get('order_ids',[])),
            'waiting_sessions':p['session_dates'].index(row['last_evaluated_session'])-p['session_dates'].index(payload['session']),
            'retry_conditions':['NEW_SESSION_OR_ACCOUNT_FACT','CURRENT_DECLARED_QUOTE','NO_UNRESOLVED_ORDER','RUNTIME_AUTHORIZED'],
            'alert_level':'ACTION_REQUIRED' if row['status']!='COMPLETED' else 'RESOLVED',
            'remaining_risk_cny':None,'risk_valuation_status':'UNKNOWN_NO_INDEPENDENT_MARK'}


def _evaluate(c,account_id,identifier,body,request):
    session(c,account_id,body['session']);refresh_intents(c,account_id)
    row=c.execute('SELECT * FROM ledger_exit_intents WHERE id=?',(identifier,)).fetchone();payload=json.loads(row['payload'])
    if body.get('blocking_reason') not in {None,'HALTED','LIMIT_DOWN','NO_LIQUIDITY','STALE_QUOTE'}:fail('LIFECYCLE_BLOCKING_REASON',status=422)
    price=l.cents(body['reference_price_cny'],positive=True)
    quote=l.OrderInput.check_time(body['quote_time'])
    qtime=datetime.fromisoformat(quote)
    if qtime.astimezone(l.ZoneInfo('Asia/Shanghai')).date().isoformat()!=body['session']:fail('LIFECYCLE_QUOTE_SESSION')
    payload['last_observation']={k:body.get(k) for k in ('session','reference_price_cny','quote_time','blocking_reason')}
    c.execute('UPDATE ledger_exit_intents SET last_evaluated_session=?,payload=? WHERE id=?',(body['session'],json.dumps(payload),identifier))
    if row['status']=='COMPLETED':return
    blocked=body.get('blocking_reason')
    if not blocked:
        try:require_running(request.app.state.var_dir);assert_order_allowed(c,account_id,body['session'])
        except Exception as exc:
            from fastapi import HTTPException
            if not isinstance(exc,HTTPException):raise
            blocked='ACCOUNT_OR_RUNTIME_RESTRICTED'
    if not blocked:
        held=next((x for x in l.positions(c,account_id,body['session']) if x['symbol']==row['symbol']),None)
        outstanding=sum(r[0] for r in c.execute("SELECT quantity-filled_quantity FROM orders WHERE account_id=? AND symbol=? AND side='SELL' AND status NOT IN ('FILLED','CANCELLED')",(account_id,row['symbol'])))
        eligible=min(held['sellable_quantity'] if held else 0,max(0,row['remaining_qty']-outstanding))
        if eligible:
            # Local synthetic quote timestamps are validated against the declared session,
            # never represented as a fresh live quote against wall clock.
            order=l.create_order(account_id,l.OrderInput(symbol=row['symbol'],side='SELL',quantity=eligible,price=l.money(price),trade_date=body['session'],client_order_id=identifier+':'+str(len(payload['order_ids'])),reason='固定净退出:'+identifier),request)
            payload['order_ids'].append(order['id'])
        elif row['remaining_qty']:blocked='TPLUS_OR_RESERVED'
    payload['last_blocking_reason']=blocked
    c.execute('UPDATE ledger_exit_intents SET payload=? WHERE id=?',(json.dumps(payload),identifier))
    c.execute('UPDATE accounts SET last_trade_date=? WHERE id=?',(body['session'],account_id))

@router.post('/accounts/{account_id}/exit-intents',status_code=201)
def exit_intent(account_id:str,body:dict,request:Request):
    _fields(body,{'symbol','session','trigger_time','reasons','reference_price_cny','quote_time'}, {'blocking_reason'})
    var=request.app.state.var_dir
    with account_coordinator(var),db(request,l.DB_NAME) as c:
        old=_start(c,account_id,body,'EXIT_INTENT',request)
        if old is not None:return old
        session(c,account_id,body['session']);symbol=l.canonical_symbol(body['symbol'])
        if c.execute("SELECT 1 FROM ledger_exit_intents WHERE account_id=? AND symbol=? AND status!='COMPLETED'",(account_id,symbol)).fetchone():fail('LIFECYCLE_PENDING_EXIT_EXISTS','已有净退出，请重评原意图不重复建单')
        reasons=body['reasons'];priority={'FORCED_RISK':0,'STRATEGY_EXIT':1,'REBALANCE':2}
        if not isinstance(reasons,list) or not 1<=len(reasons)<=20:fail('LIFECYCLE_EXIT_REASONS',status=422)
        if len({r.get('reason_id') for r in reasons})!=len(reasons):fail('LIFECYCLE_EXIT_REASONS',status=422)
        for reason in reasons:
            if set(reason)!={'reason_id','category','policy_version','desired_qty','reason'} or reason['category']not in priority or type(reason['desired_qty'])is not int or reason['desired_qty']<=0 or not all(isinstance(reason[k],str) and reason[k].strip() for k in ('reason_id','policy_version','reason')):fail('LIFECYCLE_EXIT_REASONS',status=422)
        trigger=l.OrderInput.check_time(body['trigger_time'])
        if datetime.fromisoformat(trigger).astimezone(l.ZoneInfo('Asia/Shanghai')).date().isoformat()!=body['session']:fail('LIFECYCLE_TRIGGER_SESSION')
        held=c.execute('SELECT COALESCE(SUM(quantity),0) FROM lots WHERE account_id=? AND symbol=?',(account_id,symbol)).fetchone()[0]
        if held<=0:fail('LIFECYCLE_EXIT_NO_HOLDING')
        target=min(held,max(r['desired_qty'] for r in reasons));identifier=uid('exit')
        payload={**body,'reasons':sorted(reasons,key=lambda r:(priority[r['category']],r['reason_id'])),'target_qty':target,'initial_quantity':held,'full_exit':target==held,'order_ids':[]}
        c.execute('INSERT INTO ledger_exit_intents VALUES(?,?,?,?,?,?,?,?)',(identifier,account_id,symbol,json.dumps(payload),'PENDING',target,trigger,body['session']))
        _evaluate(c,account_id,identifier,body,request)
        event(c,account_id,'EXIT_INTENT_REGISTERED',body,symbol=symbol,day=body['session'],details={'intent_id':identifier})
        return _finish(c,account_id,body,'EXIT_INTENT',{'intent':_intent_view(c,c.execute('SELECT * FROM ledger_exit_intents WHERE id=?',(identifier,)).fetchone())})

@router.post('/accounts/{account_id}/pending-exits/{identifier}/reevaluations')
def reevaluate(account_id:str,identifier:str,body:dict,request:Request):
    _fields(body,{'session','reference_price_cny','quote_time'}, {'blocking_reason'})
    var=request.app.state.var_dir
    with account_coordinator(var),db(request,l.DB_NAME) as c:
        old=_start(c,account_id,body,'EXIT_REEVALUATED:'+identifier,request)
        if old is not None:return old
        row=c.execute('SELECT * FROM ledger_exit_intents WHERE id=? AND account_id=?',(identifier,account_id)).fetchone()
        if not row:fail('LIFECYCLE_EXIT_NOT_FOUND',status=404)
        _evaluate(c,account_id,identifier,body,request)
        event(c,account_id,'EXIT_REEVALUATED',body,symbol=row['symbol'],day=body['session'],details={'intent_id':identifier})
        return _finish(c,account_id,body,'EXIT_REEVALUATED:'+identifier,{'intent':_intent_view(c,c.execute('SELECT * FROM ledger_exit_intents WHERE id=?',(identifier,)).fetchone())})

@router.get('/accounts/{account_id}/pending-exits')
def pending_exits(account_id:str,request:Request):
    with db(request,l.DB_NAME) as c:
        protocol(c,account_id,True)
        return {'items':[_intent_view(c,r) for r in c.execute('SELECT * FROM ledger_exit_intents WHERE account_id=? ORDER BY first_trigger_time,id',(account_id,))], 'event_head_sha256':head(c,account_id)}
