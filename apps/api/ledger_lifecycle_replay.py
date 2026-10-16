"""Bounded historical account evidence. Verification never grants current authority."""
from __future__ import annotations
import json
from decimal import Decimal, ROUND_HALF_UP
from fastapi import APIRouter, Request
from .core import db, digest
from . import ledger as l
from . import ledger_lifecycle as lc

router=APIRouter()
MAX_BYTES=16*1024*1024


def _bounded(value):
    if len(json.dumps(value,ensure_ascii=False,allow_nan=False).encode())>MAX_BYTES:lc.fail('LIFECYCLE_BUNDLE_LIMIT',status=413)
    return value


def build_lifecycle_bundle(c,account_id):
    protocol=lc.protocol(c,account_id,True)
    state=lc.capture(c,account_id)
    snapshot={'schema_version':'ledger-lifecycle-v1','account':lc.account_view(c,account_id),'protocol':protocol,
              'ledger_events':[dict(r) for r in c.execute('SELECT * FROM ledger_events WHERE account_id=? ORDER BY sequence',(account_id,))],
              'orders':[dict(r) for r in c.execute('SELECT * FROM orders WHERE account_id=? ORDER BY id',(account_id,))],
              'fills':[dict(r) for r in c.execute('SELECT * FROM fills WHERE account_id=? ORDER BY id',(account_id,))],
              'lots':state['lots'],'lot_origins':state['ledger_lot_origins'],'reference_adjustments':state['ledger_reference_adjustments'],
              'obligations':state['ledger_obligations'],'exit_intents':state['ledger_exit_intents'],'simulator_orders':state['ledger_simulator_orders'],
              'restrictions':state['ledger_account_restrictions'],'lot_reservations':[dict(r) for r in c.execute('SELECT r.* FROM lot_reservations r JOIN orders o ON o.id=r.order_id WHERE o.account_id=? ORDER BY r.order_id,r.lot_id',(account_id,))],
              'command_attempts':[dict(r) for r in c.execute('SELECT * FROM ledger_command_attempts WHERE account_id=? ORDER BY sequence',(account_id,))],
              'event_head_sha256':lc.head(c,account_id), 'current_authority_restored':False}
    if c.execute('PRAGMA user_version').fetchone()[0] in (3,4):
        from .ledger_cash_flow_schema import validate_schema as validate_flows
        validate_flows(c)
        snapshot['schema_version']='ledger-lifecycle-v2'
        snapshot['cash_flow_sources']=[dict(r) for r in c.execute('SELECT * FROM ledger_cash_flow_sources WHERE account_id=? ORDER BY source_key',(account_id,))]
        snapshot['cash_flow_commands']=[dict(r) for r in c.execute('SELECT r.* FROM ledger_lifecycle_requests r JOIN ledger_cash_flow_sources s ON s.account_id=r.account_id AND s.business_key=r.business_key WHERE r.account_id=? ORDER BY r.business_key',(account_id,))]
    verify_lifecycle_bundle(snapshot,digest(snapshot))
    return _bounded({'snapshot':snapshot,'expected_sha256':digest(snapshot),'canonical_snapshot_json':json.dumps(snapshot,ensure_ascii=False,sort_keys=True,separators=(',',':'),allow_nan=False)})



def _validate_account_opening(snapshot):
    """Opening cash is one immutable origin, not a repeatable cash-flow event.

    Ledger sequence is global across accounts, so this requires the first event
    in this account's ordered history, not database sequence number one.
    """
    events=snapshot['ledger_events'];account=snapshot['account']
    if (not isinstance(events,list) or not events or any(not isinstance(e,dict) for e in events)
            or events[0].get('event_type')!='ACCOUNT_OPENED'
            or sum(e.get('event_type')=='ACCOUNT_OPENED' for e in events)!=1):
        lc.fail('LIFECYCLE_OPENING_CARDINALITY','账户历史必须以唯一开户事件开始')
    opening=events[0]
    details=json.loads(opening['details']) if isinstance(opening['details'],str) else opening['details']
    initial=l.cents(account['initial_cash'])
    if (type(opening['cash_delta']) is not int or opening['cash_delta']!=initial
            or any(type(opening[k]) is not int or opening[k]!=0
                   for k in ('quantity_delta','frozen_cash_delta','frozen_quantity_delta'))
            or opening['account_id']!=account['id'] or opening['previous_hash']!=''
            or any(opening[k] is not None for k in ('order_id','symbol','trade_date'))
            or not isinstance(details,dict) or set(details)!={'name','environment','rules_version'}
            or details['name']!=account['name']
            or details['environment']!='shadow' or account['environment']!='shadow'
            or details['rules_version']!='manual-shadow-v1' or account['rules_version']!='manual-shadow-v1'):
        lc.fail('LIFECYCLE_OPENING_IDENTITY','开户现金、模式及无持仓无冻结起点必须对应固定账户身份')
    previous_sequence=0
    for event in events:
        sequence=event.get('sequence')
        if type(sequence) is not int or sequence<=previous_sequence:
            lc.fail('LIFECYCLE_EVENT_SEQUENCE','账户事件须保持数据库原始递增序号，可因其它账户事件存在间隔')
        previous_sequence=sequence


def verify_lifecycle_bundle(snapshot,expected_sha256):
    _bounded(snapshot)
    if snapshot.get('schema_version') not in {'ledger-lifecycle-v1','ledger-lifecycle-v2'} or digest(snapshot)!=expected_sha256:lc.fail('LIFECYCLE_BUNDLE_IDENTITY')
    _validate_account_opening(snapshot)
    from .ledger_cash_flow_replay import verify_cash_flow_history
    verify_cash_flow_history(snapshot)
    account=snapshot['account'];account_id=account['id'];protocol=snapshot['protocol']
    audit_head=None
    for number,row in enumerate(snapshot['command_attempts'],1):
        item=json.loads(row['payload'])
        if row['account_id']!=account_id or item['account_id']!=account_id or row['sequence']!=number or item['sequence']!=number or item['previous_sha256']!=audit_head or digest(item)!=row['sha256']:
            lc.fail('LIFECYCLE_ATTEMPT_CHAIN')
        audit_head=row['sha256']
    if account['protocol']!=protocol or protocol['account_id']!=account_id:lc.fail('LIFECYCLE_PROTOCOL_INTEGRITY')
    if len(snapshot['ledger_events'])>100000:lc.fail('LIFECYCLE_EVENT_LIMIT')
    previous='';cash=frozen=0;quantities={};frozen_qty={};fill_events={};latest=None;total_cost_in=0;total_cost_out=0
    adjusted={};obligations={};saw_protocol=False;seen_events=set()
    fills={r['id']:r for r in snapshot['fills']};orders={r['id']:r for r in snapshot['orders']}
    if len(fills)!=len(snapshot['fills']) or len(orders)!=len(snapshot['orders']):lc.fail('LIFECYCLE_DUPLICATE_IDENTITY')
    for event in snapshot['ledger_events']:
        body={k:v for k,v in event.items() if k not in {'sequence','event_hash'}}
        details=json.loads(body['details']) if isinstance(body['details'],str) else body['details'];body['details']=details
        if event['id']in seen_events or body['account_id']!=account_id or body['previous_hash']!=previous or digest(body)!=event['event_hash']:lc.fail('LIFECYCLE_EVENT_CHAIN')
        seen_events.add(event['id']);previous=event['event_hash'];cash+=event['cash_delta'];frozen+=event['frozen_cash_delta']
        if type(cash)is not int or cash<0 or frozen<0 or frozen>cash:lc.fail('LIFECYCLE_CASH_REPLAY')
        symbol=event['symbol']
        if symbol:
            quantities[symbol]=quantities.get(symbol,0)+event['quantity_delta'];frozen_qty[symbol]=frozen_qty.get(symbol,0)+event['frozen_quantity_delta']
            if quantities[symbol]<0 or frozen_qty[symbol]<0 or frozen_qty[symbol]>quantities[symbol]:lc.fail('LIFECYCLE_QUANTITY_REPLAY')
        kind=event['event_type'];command=details.get('command',{})
        if kind=='FILL':
            fill=fills.get(details.get('fill_id'));order=orders.get(event['order_id'])
            if fill is None or order is None or fill['id']in fill_events or fill['order_id']!=order['id'] or fill['account_id']!=account_id:lc.fail('LIFECYCLE_FILL_COVERAGE')
            sign=1 if order['side']=='BUY' else -1
            net=-sign*fill['quantity']*fill['price']-fill['commission']-fill['stamp_tax']
            if event['quantity_delta']!=sign*fill['quantity'] or event['cash_delta']!=net or details['execution_id']!=fill['execution_id']:lc.fail('LIFECYCLE_FILL_ECONOMICS')
            if order['side']=='BUY':total_cost_in+=fill['quantity']*fill['price']+fill['commission']
            else:total_cost_out+=net-fill['realized_pnl']
            fill_events[fill['id']]=event
        elif kind=='INITIAL_TRANSFER':
            if event['cash_delta']!=0 or event['quantity_delta']!=command['quantity']:lc.fail('LIFECYCLE_TRANSFER_ECONOMICS')
            total_cost_in+=l.cents(command['trade_cost_cny'])
            adjusted[details['lot_id']]=lc.signed(command['reference_cost_cny'])-l.cents(command['trade_cost_cny'])
        elif kind=='REFERENCE_COMPENSATION':
            if event['cash_delta'] or event['quantity_delta'] or command.get('approval_confirmed')is not True or details.get('approval_actor')!='authenticated_owner_role':lc.fail('LIFECYCLE_COMPENSATION_ECONOMICS')
            lot=command['lot_id'];adjusted[lot]=adjusted.get(lot,0)+lc.signed(command['delta_reference_cost_cny'])
        elif kind=='LIFECYCLE_FILL_APPLIED':
            fill=fills.get(details['fill_id']);before=details['before']
            if fill is None or fill['id']not in fill_events:lc.fail('LIFECYCLE_FILL_COVERAGE')
            after={r['id']:r for r in details['lifecycle_state']['lots']}
            for lot_id,old in before['lots'].items():
                if old['quantity']>after[lot_id]['quantity']:
                    value=adjusted.get(lot_id,0)
                    if value!=before['adjustments'].get(lot_id,0):lc.fail('LIFECYCLE_REFERENCE_REPLAY')
                    sold=old['quantity']-after[lot_id]['quantity']
                    part=value if sold==old['quantity'] else int((Decimal(value)*sold/old['quantity']).quantize(Decimal('1'),rounding=ROUND_HALF_UP))
                    adjusted[lot_id]=value-part
        elif kind=='LIABILITY_CONFIRMED':
            obligations[details['liability_id']]={'kind':'CONFIRMED_EXPENSE','remaining':l.cents(command['amount_cny'])}
        elif kind in {'LIABILITY_SETTLED','LIABILITY_REVERSED'}:
            ob=obligations.get(details['liability_id']);amount=l.cents(command['amount_cny'])
            if ob is None or ob['remaining']<amount or event['cash_delta']!=(-amount if kind=='LIABILITY_SETTLED' else 0):lc.fail('LIFECYCLE_LIABILITY_REPLAY')
            ob['remaining']-=amount
        elif kind=='CORPORATE_ACTION_RECORDED':
            identifier=details['action_id']
            if command['kind']=='BONUS_SHARES':obligations[identifier]={'kind':'BONUS_SHARES','remaining':command['share_quantity']}
            else:
                obligations[identifier]={'kind':'CASH_DIVIDEND','remaining':l.cents(command['gross_cash_cny'])}
                obligations[identifier+'_tax']={'kind':'TAX_WITHHOLDING','remaining':l.cents(command['tax_cny'])}
        elif kind=='CORPORATE_ACTION_CREDITED':
            identifier=details['action_id'];ob=obligations.get(identifier)
            if ob is None or ob['remaining']<=0:lc.fail('LIFECYCLE_ACTION_REPLAY')
            if ob['kind']=='BONUS_SHARES':
                if event['quantity_delta']!=ob['remaining'] or event['cash_delta']:lc.fail('LIFECYCLE_ACTION_REPLAY')
            else:
                tax=obligations[identifier+'_tax']
                if event['cash_delta']!=ob['remaining']-tax['remaining'] or event['quantity_delta']:lc.fail('LIFECYCLE_ACTION_REPLAY')
                tax['remaining']=0
            ob['remaining']=0
        elif kind=='LIFECYCLE_PROTOCOL':
            if saw_protocol or body['previous_hash']!=protocol['baseline_head']:lc.fail('LIFECYCLE_PROTOCOL_INTEGRITY')
            saw_protocol=True
        if 'lifecycle_state'in details:latest=details['lifecycle_state']
    if not saw_protocol or previous!=snapshot['event_head_sha256'] or account['event_head_sha256']!=previous:lc.fail('LIFECYCLE_HEAD_MISMATCH')
    if set(fill_events)!=set(fills):lc.fail('LIFECYCLE_FILL_COVERAGE')
    if l.cents(account['cash'])!=cash or l.cents(account['frozen_cash'])!=frozen or l.cents(account['available_cash'])!=cash-frozen:lc.fail('LIFECYCLE_CASH_REPLAY')
    actual_q={};actual_cost=0
    for lot in snapshot['lots']:
        if lot['account_id']!=account_id or lot['quantity']<0 or lot['cost']<0:lc.fail('LIFECYCLE_LOT_INTEGRITY')
        actual_q[lot['symbol']]=actual_q.get(lot['symbol'],0)+lot['quantity'];actual_cost+=lot['cost']
    if {k:v for k,v in actual_q.items() if v}!={k:v for k,v in quantities.items() if v} or actual_cost!=total_cost_in-total_cost_out:lc.fail('LIFECYCLE_COST_QUANTITY_REPLAY')
    actual_frozen={}
    lots={r['id']:r for r in snapshot['lots']}
    for reservation in snapshot['lot_reservations']:
        lot=lots.get(reservation['lot_id']);order=orders.get(reservation['order_id'])
        if lot is None or order is None or order['side']!='SELL' or order['status']in {'FILLED','CANCELLED'} or reservation['quantity']<=0:lc.fail('LIFECYCLE_RESERVATION_INTEGRITY')
        actual_frozen[lot['symbol']]=actual_frozen.get(lot['symbol'],0)+reservation['quantity']
    if actual_frozen!={k:v for k,v in frozen_qty.items() if v}:lc.fail('LIFECYCLE_RESERVATION_REPLAY')
    if {r['lot_id'] for r in snapshot['lot_origins']}!=set(lots):lc.fail('LIFECYCLE_ORIGIN_COVERAGE')
    for origin in snapshot['lot_origins']:
        payload=json.loads(origin['payload'])
        if digest(payload)!=origin['sha256'] or origin['account_id']!=account_id:lc.fail('LIFECYCLE_ORIGIN_INTEGRITY')
        if origin['source_kind']=='FILL' and (origin['source_key']not in fills or lots[origin['lot_id']]['fill_id']!=origin['source_key']):lc.fail('LIFECYCLE_ORIGIN_INTEGRITY')
    actual_adjust={r['lot_id']:r['remaining_cents'] for r in snapshot['reference_adjustments']}
    if set(actual_adjust)!=set(lots) or any(value!=adjusted.get(key,0) for key,value in actual_adjust.items()):lc.fail('LIFECYCLE_REFERENCE_REPLAY')
    if {r['id'] for r in snapshot['obligations']}!=set(obligations):lc.fail('LIFECYCLE_OBLIGATION_COVERAGE')
    for row in snapshot['obligations']:
        if row['kind']!=obligations[row['id']]['kind'] or row['remaining']!=obligations[row['id']]['remaining']:lc.fail('LIFECYCLE_OBLIGATION_REPLAY')
    mappings={'lots':'lots','lot_origins':'ledger_lot_origins','reference_adjustments':'ledger_reference_adjustments','obligations':'ledger_obligations','exit_intents':'ledger_exit_intents','simulator_orders':'ledger_simulator_orders','restrictions':'ledger_account_restrictions'}
    if latest is None or any(snapshot[key]!=latest[target] for key,target in mappings.items()):lc.fail('LIFECYCLE_MATERIALIZED_REPLAY')
    cash_a=sum(r['remaining'] for r in obligations.values() if r['kind']=='CASH_DIVIDEND');debt=sum(r['remaining'] for r in obligations.values() if r['kind']in {'CONFIRMED_EXPENSE','TAX_WITHHOLDING'})
    if l.cents(account['receivables_cny'])!=cash_a or l.cents(account['liabilities_cny'])!=debt or l.cents(account['available_to_increase_risk_cny'])!=max(0,cash-frozen-debt):lc.fail('LIFECYCLE_NET_ASSET_COMPONENTS')
    _independent_replay(snapshot)
    return {'status':'VERIFIED_HISTORICAL_ACCOUNTING','account':account,'event_head_sha256':previous,'live_authorized':False,'current_authority_restored':False,'scope':'LOCAL_SIMULATOR_HISTORY_NOT_REAL_FORWARD_EVIDENCE'}

@router.get('/accounts/{account_id}/lifecycle/bundle')
def bundle(account_id:str,request:Request):
    with db(request,l.DB_NAME) as c:return build_lifecycle_bundle(c,account_id)
@router.get('/accounts/{account_id}/lifecycle/replay')
def replay(account_id:str,request:Request):
    with db(request,l.DB_NAME) as c:
        value=build_lifecycle_bundle(c,account_id)
        return verify_lifecycle_bundle(value['snapshot'],value['expected_sha256'])
@router.post('/accounts/lifecycle/verify')
def verify(body:dict):
    _bounded(body)
    if set(body)-{'snapshot','expected_sha256','canonical_snapshot_json'} or not {'snapshot','expected_sha256'}<=set(body):lc.fail('LIFECYCLE_VERIFY_INPUT',status=422)
    snapshot=body['snapshot']
    try:
        if body.get('canonical_snapshot_json') is not None:
            decoded=json.loads(body['canonical_snapshot_json'])
            if decoded!=snapshot:lc.fail('LIFECYCLE_CANONICAL_MISMATCH')
            snapshot=decoded
        return verify_lifecycle_bundle(snapshot,body['expected_sha256'])
    except (ValueError,TypeError,KeyError):lc.fail('LIFECYCLE_BUNDLE_INVALID',status=422)


def _independent_replay(snapshot):
    """Reconstruct FIFO lots/reservations and local transport from original events.

    Captured materialized state is comparison evidence only, never the input balance.
    """
    _validate_account_opening(snapshot)
    raw_lots={x['id']:x for x in snapshot['lots']};orders={x['id']:x for x in snapshot['orders']};fills={x['id']:x for x in snapshot['fills']}
    origins={x['lot_id']:x for x in snapshot['lot_origins']};by_fill={x['source_key']:x['lot_id'] for x in snapshot['lot_origins'] if x['source_kind']=='FILL'}
    lots={};reserved={};states={};remote={};totals={};refs={};intents={};restriction_states={};asynchronous=False
    days=snapshot['protocol']['session_dates'];obligations={};first_session=None
    allowed={'ACCOUNT_OPENED','ORDER_ACCEPTED','FILL','CANCEL_CONFIRMED','RECONCILIATION','LIFECYCLE_PROTOCOL',
             'INITIAL_TRANSFER','REFERENCE_COMPENSATION','LIABILITY_CONFIRMED','LIABILITY_SETTLED','LIABILITY_REVERSED',
             'CORPORATE_ACTION_RECORDED','CORPORATE_ACTION_CREDITED','SIMULATOR_ORDER_PENDING','LIFECYCLE_FILL_APPLIED',
             'SIMULATOR_CANCEL_REQUESTED','SIMULATOR_CANCEL_CONFIRMED','SIMULATOR_DISPATCH','SIMULATOR_QUERY','SIMULATOR_CANCEL_CONFIRM',
             'EXIT_INTENT_REGISTERED','EXIT_REEVALUATED'}
    if snapshot['schema_version']=='ledger-lifecycle-v2': allowed.update({'DEPOSIT','WITHDRAWAL'})
    def rounding(numerator,denominator):
        return int((Decimal(numerator)/Decimal(denominator)).quantize(Decimal('1'),rounding=ROUND_HALF_UP))
    def held_quantity(symbol):return sum(x['quantity'] for x in lots.values() if x['symbol']==symbol)
    def eligible(identifier,day):
        lot=lots[identifier];origin=json.loads(origins[identifier]['payload'])
        if asynchronous:
            gate=origin.get('sellable_from_session')
            return day in days and (day>=gate if gate else lot['buy_date']<day)
        return lot['buy_date']<day
    def held_reservation(identifier):return sum(value.get(identifier,0) for value in reserved.values())
    for event in snapshot['ledger_events']:
        kind=event['event_type'];details=json.loads(event['details']);body=details.get('command',{});oid=event['order_id'];day=event['trade_date']
        if kind not in allowed:lc.fail('LIFECYCLE_UNSUPPORTED_EVENT')
        if asynchronous and (day is None or day not in days or (first_session is not None and day<first_session)):lc.fail('LIFECYCLE_BUSINESS_SESSION')
        if asynchronous:first_session=day
        monetary={'ACCOUNT_OPENED','FILL','LIABILITY_SETTLED','CORPORATE_ACTION_CREDITED','DEPOSIT','WITHDRAWAL'}
        quantity_kinds={'FILL','INITIAL_TRANSFER','CORPORATE_ACTION_CREDITED'}
        if kind not in monetary and event['cash_delta'] or kind not in quantity_kinds and event['quantity_delta']:lc.fail('LIFECYCLE_EVENT_DELTA_KIND')
        if kind not in {'ORDER_ACCEPTED','FILL','CANCEL_CONFIRMED'} and (event['frozen_cash_delta'] or event['frozen_quantity_delta']):lc.fail('LIFECYCLE_EVENT_DELTA_KIND')
        if kind=='LIFECYCLE_PROTOCOL':
            asynchronous=True;first_session=day
            if day not in days:lc.fail('LIFECYCLE_BUSINESS_SESSION')
        elif kind=='WITHDRAWAL':
            if any(v=='ACTIVE' for v in restriction_states.values()) or any(v=='UNKNOWN' for v in states.values()):
                lc.fail('CASH_FLOW_HISTORICAL_RESTRICTION')
        elif kind=='INITIAL_TRANSFER':
            identifier=details['lot_id'];raw=raw_lots.get(identifier)
            if raw is None or raw['fill_id'] is not None or identifier in lots:lc.fail('LIFECYCLE_TRANSFER_IDENTITY')
            if body['acquired_session']!=day or origins[identifier]['source_kind']!='INITIAL_TRANSFER':lc.fail('LIFECYCLE_TRANSFER_IDENTITY')
            lots[identifier]={'quantity':body['quantity'],'cost':l.cents(body['trade_cost_cny']),'symbol':event['symbol'],'buy_date':day}
            refs[identifier]=lc.signed(body['reference_cost_cny'])-lots[identifier]['cost']
        elif kind=='ORDER_ACCEPTED':
            order=orders.get(oid)
            if order is None or oid in states or order['quantity']!=details['quantity'] or order['side']!=details['side'] or order['price']!=l.cents(details['price']) or order['trade_date']!=day or order['symbol']!=event['symbol']:lc.fail('LIFECYCLE_ORDER_SOURCE')
            totals[oid]={'quantity':0,'notional':0,'commission':0,'stamp_tax':0,'reserved_cash':0}
            states[oid]='ACCEPTED';reserved[oid]={}
            if order['side']=='SELL':
                need=order['quantity']
                for identifier in sorted(lots,key=lambda i:(lots[i]['buy_date'],raw_lots[i]['created_at'],i)):
                    lot=lots[identifier]
                    if lot['symbol']!=order['symbol'] or not eligible(identifier,day):continue
                    take=min(need,lot['quantity']-held_reservation(identifier))
                    if take:reserved[oid][identifier]=take;need-=take
                    if need==0:break
                if need or event['frozen_quantity_delta']!=order['quantity'] or event['frozen_cash_delta']:lc.fail('LIFECYCLE_SELL_RESERVATION')
            else:
                expected=order['quantity']*order['price']+l.fee(order['quantity']*order['price'])
                totals[oid]['reserved_cash']=expected
                if event['frozen_cash_delta']!=expected or event['frozen_quantity_delta']:lc.fail('LIFECYCLE_BUY_RESERVATION')
        elif kind=='SIMULATOR_ORDER_PENDING':
            if not asynchronous or states.get(oid)!='ACCEPTED' or oid in remote:lc.fail('LIFECYCLE_TRANSPORT_TRANSITION')
            states[oid]='SUBMIT_PENDING';remote[oid]={'remote_status':'NOT_SENT','dispatch_state':'PENDING'}
        elif kind=='SIMULATOR_DISPATCH':
            if body['outcome']=='REJECT':
                if states.get(oid)!='CANCELLED':lc.fail('LIFECYCLE_TRANSPORT_TRANSITION')
            else:
                if states.get(oid)!='SUBMIT_PENDING' or remote[oid]['remote_status']!='NOT_SENT':lc.fail('LIFECYCLE_TRANSPORT_TRANSITION')
                remote[oid]={'remote_status':'ACCEPTED','dispatch_state':body['outcome']}
                states[oid]='UNKNOWN' if body['outcome']=='ACK_LOST' else 'ACCEPTED'
                restriction_states[('ORDER_OUTCOME_UNKNOWN',oid)]='ACTIVE' if states[oid]=='UNKNOWN' else 'RESOLVED'
        elif kind=='SIMULATOR_QUERY':
            if oid not in remote or remote[oid]['remote_status']=='NOT_SENT':lc.fail('LIFECYCLE_TRANSPORT_TRANSITION')
            if states[oid]=='UNKNOWN':states[oid]=remote[oid]['remote_status'];restriction_states[('ORDER_OUTCOME_UNKNOWN',oid)]='RESOLVED'
        elif kind=='SIMULATOR_CANCEL_REQUESTED':
            if states.get(oid) not in {'ACCEPTED','PARTIALLY_FILLED','UNKNOWN'}:lc.fail('LIFECYCLE_TRANSPORT_TRANSITION')
            states[oid]='CANCEL_REQUESTED'
        elif kind=='FILL':
            fill=fills[details['fill_id']];order=orders[oid];total=totals[oid]
            if states[oid] not in {'ACCEPTED','PARTIALLY_FILLED','UNKNOWN','CANCEL_REQUESTED'}:lc.fail('LIFECYCLE_FILL_STATE')
            if oid in remote and remote[oid]['remote_status'] not in {'ACCEPTED','PARTIALLY_FILLED'}:lc.fail('LIFECYCLE_FILL_STATE')
            if fill['quantity']<=0 or total['quantity']+fill['quantity']>order['quantity'] or (order['side']=='BUY' and fill['price']>order['price']) or (order['side']=='SELL' and fill['price']<order['price']):lc.fail('LIFECYCLE_FILL_LIMIT')
            notional=fill['quantity']*fill['price'];cum=total['notional']+notional
            commission=l.fee(cum)-total['commission'];tax=l.stamp(cum)-total['stamp_tax'] if order['side']=='SELL' else 0
            if fill['commission']!=commission or fill['stamp_tax']!=tax:lc.fail('LIFECYCLE_FEE_REPLAY')
            old_reserved=total['reserved_cash'];total['quantity']+=fill['quantity'];total['notional']=cum;total['commission']+=commission;total['stamp_tax']+=tax
            residual=order['quantity']-total['quantity'];total['reserved_cash']=(residual*order['price']+l.fee(cum+residual*order['price'])-l.fee(cum)) if residual and order['side']=='BUY' else 0
            if event['frozen_cash_delta']!=total['reserved_cash']-old_reserved:lc.fail('LIFECYCLE_FILL_RESERVATION')
            consumed=0
            if order['side']=='BUY':
                identifier=by_fill.get(fill['id'])
                if identifier is None or identifier in lots:lc.fail('LIFECYCLE_FILL_ORIGIN')
                lots[identifier]={'symbol':order['symbol'],'quantity':fill['quantity'],'cost':notional+commission,'buy_date':day};refs[identifier]=0
                if event['frozen_quantity_delta'] or fill['realized_pnl']:lc.fail('LIFECYCLE_BUY_ECONOMICS')
            else:
                need=fill['quantity']
                for identifier in sorted(reserved[oid],key=lambda i:(lots[i]['buy_date'],raw_lots[i]['created_at'],i)):
                    qty=reserved[oid][identifier];take=min(qty,need)
                    if not take:continue
                    lot=lots[identifier];cost=lot['cost'] if take==lot['quantity'] else rounding(lot['cost']*take,lot['quantity'])
                    adjustment=refs[identifier] if take==lot['quantity'] else rounding(refs[identifier]*take,lot['quantity'])
                    refs[identifier]-=adjustment;lot['quantity']-=take;lot['cost']-=cost;consumed+=cost;need-=take;reserved[oid][identifier]-=take
                    if need==0:break
                if need or event['frozen_quantity_delta']!=-fill['quantity'] or fill['realized_pnl']!=notional-commission-tax-consumed:lc.fail('LIFECYCLE_FIFO_REALIZED_REPLAY')
            current='FILLED' if residual==0 else 'PARTIALLY_FILLED'
            if oid in remote:remote[oid]['remote_status']=current
            states[oid]=states[oid] if residual and states[oid]in {'UNKNOWN','CANCEL_REQUESTED'} else current
            if oid in remote and current=='FILLED':restriction_states[('ORDER_OUTCOME_UNKNOWN',oid)]='RESOLVED'
        elif kind=='CANCEL_CONFIRMED':
            if states.get(oid) not in {'ACCEPTED','PARTIALLY_FILLED','CANCEL_REQUESTED','SUBMIT_PENDING','UNKNOWN'}:lc.fail('LIFECYCLE_CANCEL_STATE')
            cancelled_remaining_qty=orders[oid]['quantity']-totals[oid]['quantity']
            if event['frozen_cash_delta']!=-totals[oid]['reserved_cash'] or event['frozen_quantity_delta']!=(-cancelled_remaining_qty if orders[oid]['side']=='SELL' else 0):lc.fail('LIFECYCLE_CANCEL_RESERVATION')
            totals[oid]['reserved_cash']=0;reserved[oid]={};states[oid]='CANCELLED'
        elif kind=='SIMULATOR_CANCEL_CONFIRMED':
            if states.get(oid)!='CANCELLED':lc.fail('LIFECYCLE_CANCEL_STATE')
            remote[oid]={'remote_status':'CANCELLED','dispatch_state':'CANCEL_CONFIRMED'};restriction_states[('ORDER_OUTCOME_UNKNOWN',oid)]='RESOLVED'
        elif kind=='REFERENCE_COMPENSATION':
            lot=body['lot_id']
            if lot not in lots or lots[lot]['quantity']<=0 or body.get('approval_confirmed') is not True or details['lot_quantity_at_approval']!=lots[lot]['quantity']:lc.fail('LIFECYCLE_REFERENCE_APPROVAL')
            refs[lot]+=lc.signed(body['delta_reference_cost_cny'])
        elif kind=='CORPORATE_ACTION_RECORDED':
            if details['beneficiary_quantity']!=held_quantity(event['symbol']) or held_quantity(event['symbol'])<=0 or day!=body['record_session'] or body['credit_session']<=day:lc.fail('LIFECYCLE_ACTION_RECORD_SOURCE')
            obligations[details['action_id']]={'body':body,'credited':False}
        elif kind=='CORPORATE_ACTION_CREDITED':
            obligation=obligations.get(details['action_id'])
            if obligation is None or obligation['credited'] or day<obligation['body']['credit_session']:lc.fail('LIFECYCLE_ACTION_CREDIT_SOURCE')
            obligation['credited']=True
            if obligation['body']['kind']=='BONUS_SHARES':
                identifier=details['lot_id'];qty=obligation['body']['share_quantity']
                if identifier in lots or origins[identifier]['source_key']!=details['action_id']:lc.fail('LIFECYCLE_BONUS_ORIGIN')
                lots[identifier]={'symbol':event['symbol'],'quantity':qty,'cost':0,'buy_date':day};refs[identifier]=0
        elif kind=='RECONCILIATION' and asynchronous:
            restriction_states[('RECONCILIATION','account')]='ACTIVE' if details['status']=='MISMATCH' else 'RESOLVED'
        elif kind=='EXIT_INTENT_REGISTERED':
            identifier=details['intent_id'];reasons=body['reasons'];qty=held_quantity(event['symbol'])
            if identifier in intents or qty<=0 or not reasons:lc.fail('LIFECYCLE_EXIT_IDENTITY')
            intents[identifier]={'symbol':event['symbol'],'target_qty':min(qty,max(r['desired_qty'] for r in reasons)),'initial_quantity':qty,'reasons':reasons,'first_trigger_time':body['trigger_time'],'session':day,'latest':body}
        elif kind=='EXIT_REEVALUATED':
            identifier=details['intent_id']
            if identifier not in intents or day<intents[identifier]['session']:lc.fail('LIFECYCLE_EXIT_IDENTITY')
            intents[identifier]['latest']=body
    if set(lots)!=set(raw_lots):lc.fail('LIFECYCLE_LOT_COVERAGE')
    for identifier,value in lots.items():
        if any(raw_lots[identifier][key]!=value[key] for key in ('quantity','cost','symbol','buy_date')):lc.fail('LIFECYCLE_FIFO_LOT_REPLAY')
    if refs!={r['lot_id']:r['remaining_cents'] for r in snapshot['reference_adjustments']}:lc.fail('LIFECYCLE_REFERENCE_REPLAY')
    expected_reservations={(oid,lot):qty for oid,items in reserved.items() for lot,qty in items.items() if qty}
    actual_reservations={(r['order_id'],r['lot_id']):r['quantity'] for r in snapshot['lot_reservations']}
    if expected_reservations!=actual_reservations:lc.fail('LIFECYCLE_RESERVATION_REPLAY')
    for oid,order in orders.items():
        if states.get(oid)!=order['status'] or any(totals[oid][a]!=order[b] for a,b in [('quantity','filled_quantity'),('notional','filled_notional'),('commission','commission'),('stamp_tax','stamp_tax'),('reserved_cash','reserved_cash')]):lc.fail('LIFECYCLE_ORDER_REPLAY')
    if set(remote)!={r['order_id'] for r in snapshot['simulator_orders']}:lc.fail('LIFECYCLE_REMOTE_COVERAGE')
    for row in snapshot['simulator_orders']:
        if any(row[k]!=remote[row['order_id']][k] for k in ('remote_status','dispatch_state')):lc.fail('LIFECYCLE_REMOTE_REPLAY')
    if restriction_states!={(r['reason'],r['source_id']):r['status'] for r in snapshot['restrictions']}:lc.fail('LIFECYCLE_RESTRICTION_REPLAY')
    if set(intents)!={r['id'] for r in snapshot['exit_intents']}:lc.fail('LIFECYCLE_EXIT_COVERAGE')
    for row in snapshot['exit_intents']:
        expected=intents[row['id']];payload=json.loads(row['payload']);linked=[o for o in orders.values() if o['client_order_id'].startswith(row['id']+':')]
        if set(payload['order_ids'])!={o['id'] for o in linked} or len(payload['order_ids'])!=len(linked) or payload['target_qty']!=expected['target_qty'] or payload['initial_quantity']!=expected['initial_quantity'] or payload['full_exit']!=(expected['target_qty']==expected['initial_quantity']) or row['first_trigger_time']!=expected['first_trigger_time']:lc.fail('LIFECYCLE_EXIT_REPLAY')
        if sorted(payload['reasons'],key=lambda x:x['reason_id'])!=sorted(expected['reasons'],key=lambda x:x['reason_id']):lc.fail('LIFECYCLE_EXIT_REASONS')
        held=held_quantity(row['symbol']);left=held if payload['full_exit'] else min(held,max(0,payload['target_qty']-sum(o['filled_quantity'] for o in linked)))
        pending=sum(r['remaining'] for r in snapshot['obligations'] if r['kind']=='BONUS_SHARES' and json.loads(r['payload'])['symbol']==row['symbol'])
        if row['remaining_qty']!=left or row['status']!=('COMPLETED' if left==0 and pending==0 else 'PENDING'):lc.fail('LIFECYCLE_EXIT_REMAINING')
    account=snapshot['account'];positions={p['symbol']:p for p in account['positions']};symbols={x['symbol'] for x in lots.values() if x['quantity']}
    if len(positions)!=len(account['positions']) or set(positions)!=symbols:lc.fail('LIFECYCLE_POSITION_COVERAGE')
    unsettled=[{'symbol':json.loads(r['payload'])['symbol'],'quantity':r['remaining'],'source_id':r['id']} for r in snapshot['obligations'] if r['kind']=='BONUS_SHARES' and r['remaining']]
    if sorted(account['unsettled_positions'],key=lambda r:r['source_id'])!=sorted(unsettled,key=lambda r:r['source_id']):lc.fail('LIFECYCLE_UNSETTLED_POSITION')
    for symbol,position in positions.items():
        ids=[i for i,x in lots.items() if x['symbol']==symbol and x['quantity']]
        quantity=sum(lots[i]['quantity'] for i in ids);cost=sum(lots[i]['cost'] for i in ids);adj=sum(refs[i] for i in ids)
        sellable=sum(lots[i]['quantity']-held_reservation(i) for i in ids if eligible(i,account['as_of']))
        frozen=sum(held_reservation(i) for i in ids);today=sum(lots[i]['quantity'] for i in ids if lots[i]['buy_date']==account['as_of'])
        if any(position[k]!=v for k,v in {'quantity':quantity,'sellable_quantity':sellable,'frozen_quantity':frozen,'today_buy_quantity':today,'unsettled_quantity':sum(r['quantity'] for r in unsettled if r['symbol']==symbol),'cost':l.money(cost),'trade_cost_cny':l.money(cost),'reference_cost_cny':l.money(cost+adj)}.items()):lc.fail('LIFECYCLE_POSITION_REPLAY')
    if account['reference_cost_cny']!=l.money(sum(x['cost']+refs[i] for i,x in lots.items() if x['quantity'])):lc.fail('LIFECYCLE_REFERENCE_TOTAL')
