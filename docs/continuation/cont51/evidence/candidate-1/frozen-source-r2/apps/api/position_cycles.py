"""Cutoff-bound FIFO research cost cycles, never broker cost or causal attribution."""
from __future__ import annotations
from datetime import date
from decimal import Decimal,ROUND_HALF_UP
from copy import deepcopy
from fastapi import HTTPException
from .core import digest
from .ledger_attribution import evaluate_ledger_attribution,cents,SUPPORTED
from .portfolio_evaluation import amount

VERSION='position-cycles-v1'


def invalid(message):raise HTTPException(422,{'code':'POSITION_CYCLE_INTEGRITY','message':message})


def position_cycles(report,flow_version,*,start_date,end_date,cost_policy=None):
    for day in (start_date,end_date):
        if str(date.fromisoformat(day))!=day:invalid('日期必须规范')
    if start_date>end_date:invalid('持仓区间倒置')
    # The authority boundary checks complete ledger, checkpoints and fill semantics,
    # including the unseen suffix, without using suffix facts as cutoff evidence.
    verified=evaluate_ledger_attribution(report,flow_version=flow_version)
    policy=deepcopy(cost_policy) if cost_policy is not None else {'method':'FIFO_CENTS_V1','initial_cost_basis':[]}
    if not isinstance(policy,dict) or set(policy)!={'method','initial_cost_basis'} or policy['method']!='FIFO_CENTS_V1' or not isinstance(policy['initial_cost_basis'],list) or len(policy['initial_cost_basis'])>100:
        invalid('必须使用固定FIFO_CENTS_V1初始成本声明')
    all_events=report.get('ledger',[])
    if (not report.get('valuation_checkpoints') or report.get('action_coverage')=='LEGACY_UNVERIFIED_ACTION_COVERAGE'
            or 'INDEPENDENT_LEDGER_EVALUATION_UNAVAILABLE' in verified.get('reasons',[])):
        return {'schema_version':VERSION,'status':'UNKNOWN','positions':[],'open_cycles':[],'closed_cycles':[],
            'summary':{'closed_cycle_count':None,'eligible_closed_cycle_count':None,'unknown_closed_cycle_count':None,
                       'open_cycle_count':None,'wins':None,'losses':None,'breakeven':None,'win_rate':None,
                       'denominator':'UNAVAILABLE_UNVERIFIED_LEDGER_COVERAGE'},
            'exit_explanations':[],'source':{'ledger_sha256':digest(report.get('ledger')),
                'fills_sha256':digest(report.get('fills')),'cost_policy':policy,'cost_policy_sha256':digest(policy),
                'start_date':start_date,'end_date':end_date},
            'definitions':{'coverage':'EMPTY_VIEW_IS_UNKNOWN_NOT_ZERO_POSITIONS_OR_ZERO_CYCLES'},
            'warnings':['INDEPENDENT_LEDGER_EVALUATION_UNAVAILABLE','REAL_TRADING_ELIGIBILITY_UNKNOWN','NO_AUTOMATIC_APPROVAL']}
    if len(all_events)>100000:invalid('账本超出有界成本评价预算')
    initial={e['event_id']:e for e in all_events if e['event_type']=='INITIAL_POSITION'};declared={}
    for item in policy['initial_cost_basis']:
        if not isinstance(item,dict) or set(item)!={'event_id','symbol','quantity','cost_cny','reason'}:invalid('初始成本声明字段不完整')
        eid=item['event_id'];event=initial.get(eid)
        if eid in declared or event is None or type(item['quantity']) is not int or item['quantity']!=event['quantity_delta'] or item['symbol']!=event['symbol'] or not isinstance(item['reason'],str) or not item['reason'].strip():invalid('初始成本声明必须唯一绑定原初始持仓事件')
        declared[eid]=cents(item['cost_cny'])
    events=[e for e in all_events if e['date']<=end_date]
    fills={f['ledger_event_id']:f for f in report.get('fills',[]) if f['date']<=end_date}
    checkpoints=[p for p in report.get('valuation_checkpoints',[]) if p['date']<=end_date]
    final=checkpoints[-1] if checkpoints else None
    lots={};active={};cycles=[];rights={};unknown_symbols=set();all_reasons=set()
    if verified['status']!='EXACT':all_reasons.add('INDEPENDENT_LEDGER_QUALIFICATION_UNKNOWN')
    if final is None:all_reasons.add('NO_CUTOFF_VALUATION_CHECKPOINT')

    def cycle(symbol,event,initial_position=False):
        if symbol not in active:
            value={'cycle_id':'pc_'+digest({'event':event['event_id'],'symbol':symbol})[:24],'symbol':symbol,
                'opened_at':event['date'],'closed_at':None,'status':'OPEN','left_censored':initial_position,
                'realized_cents':0,'dividend_cents':0,'fees_cents':0,'pending':set(),
                'fill_ids':[],'event_ids':[],'reasons':set(),'cost_authority':'DECLARED_NOT_BROKER_VERIFIED' if initial_position and event['event_id'] in declared else 'UNKNOWN' if initial_position else 'VERIFIED_RESEARCH_FILL_COST'}
            if initial_position and event['event_id'] not in declared:value['reasons'].add('INITIAL_COST_UNKNOWN')
            if initial_position:value['reasons'].add('LEFT_CENSORED_INITIAL_POSITION')
            active[symbol]=value;cycles.append(value)
        return active[symbol]

    def quantity(symbol,pending=None):
        return sum(l['quantity'] for l in lots.get(symbol,[]) if pending is None or l['pending']==pending)

    def close(symbol,day):
        current=active.get(symbol)
        if current and quantity(symbol)==0 and not current['pending']:
            current.update(status='CLOSED',closed_at=day);active.pop(symbol)

    def addlot(symbol,event,qty,cost,owner,pending=False):
        lots.setdefault(symbol,[]).append({'lot_id':event['event_id'],'source_event_id':event['event_id'],
            'acquired_date':event['date'],'quantity':qty,'cost_cents':cost,'pending':pending,'cycle_id':owner['cycle_id']})

    for event in events:
        kind=event['event_type'];symbol=event.get('symbol');eid=event['event_id'];day=event['date'];qty=event.get('quantity_delta',0)
        if kind not in SUPPORTED:
            all_reasons.add('UNSUPPORTED_EVENT:'+kind)
            if symbol:
                unknown_symbols.add(symbol);owner=cycle(symbol,event);owner['reasons'].add('UNSUPPORTED_EVENT:'+kind)
                if qty>0:addlot(symbol,event,qty,None,owner)
                elif qty<0:
                    left=-qty
                    for lot in lots.get(symbol,[]):
                        take=min(left,lot['quantity']);lot['quantity']-=take;lot['cost_cents']=None;left-=take
                    if left:invalid('未知事件造成无法解释的负持仓')
            continue
        if kind=='INITIAL_POSITION':
            owner=cycle(symbol,event,True);addlot(symbol,event,qty,declared.get(eid),owner);owner['event_ids'].append(eid)
        elif kind=='SIMULATED_FILL':
            fill=fills[eid];owner=cycle(symbol,event);owner['fill_ids'].append(fill['fill_id']);owner['event_ids'].append(eid)
            fee=cents(fill['fee_cny']);owner['fees_cents']+=fee
            if qty>0:addlot(symbol,event,qty,cents(fill['notional_cny'])+fee,owner)
            else:
                left=-qty;consumed=0;known=True;allocations=[]
                for lot in lots.get(symbol,[]):
                    if not left:break
                    if lot['pending'] or not lot['quantity']:continue
                    take=min(left,lot['quantity']);before=lot['quantity'];cost=lot['cost_cents']
                    part=None if cost is None else cost if take==before else int((Decimal(cost)*take/before).quantize(Decimal(1),rounding=ROUND_HALF_UP))
                    if part is None:known=False
                    else:consumed+=part;lot['cost_cents']-=part
                    lot['quantity']-=take;left-=take
                    allocations.append({'lot_id':lot['lot_id'],'quantity':take,'consumed_cost_cny':amount(part) if part is not None else None})
                if left:invalid('卖出数量超过截止时已到账批次')
                owner.setdefault('sales',[]).append({'fill_id':fill['fill_id'],'date':day,'quantity':-qty,'proceeds_after_fee_cny':amount(cents(fill['notional_cny'])-fee),'sell_fee_cny':amount(fee),'consumed_cost_cny':amount(consumed) if known else None,'realized_pnl_cny':amount(cents(fill['notional_cny'])-fee-consumed) if known else None,'allocations':allocations})
                if known and owner['realized_cents'] is not None:owner['realized_cents']+=cents(fill['notional_cny'])-fee-consumed
                else:owner['realized_cents']=None;owner['reasons'].add('SOLD_COST_UNKNOWN')
            close(symbol,day)
        elif kind=='ACTION_RECORD':
            if event.get('entitlement_quantity',0):
                owner=cycle(symbol,event);owner['pending'].add(event['action_id']);owner['event_ids'].append(eid)
                rights[event['action_id']]={'owner':owner,'symbol':symbol,'cash':None,'shares':None}
        elif kind in ('ACTION_EX_CASH','ACTION_EX_SHARES','ACTION_SPLIT'):
            action=event['action_id'];right=rights.get(action)
            if right is None:
                if event.get('receivable_cash_delta_cents',0) or any(event.get('receivable_share_delta',{}).values()) or qty:invalid('非零权益缺少已持有登记来源')
                continue
            owner=right['owner'];owner['event_ids'].append(eid)
            if kind=='ACTION_EX_CASH':
                net=event['gross_dividend_cents']-event['withholding_cents'];owner['dividend_cents']+=net;right['cash']=net
            elif kind=='ACTION_EX_SHARES':
                new=event['receivable_share_delta'].get(symbol,0);right['shares']=new
                if new:addlot(symbol,event,new,0,owner,True)
            else:
                held=quantity(symbol,False);target=held+qty
                if held<=0 or target<0:invalid('拆分缺少有效原持股')
                ratio=Decimal(target)/held
                if any(Decimal(l['quantity'])*ratio!=(Decimal(l['quantity'])*ratio).to_integral_value() for l in lots.get(symbol,[]) if not l['pending']):
                    invalid('拆分不能生成小数成本批次')
                for lot in lots.get(symbol,[]):
                    if not lot['pending']:lot['quantity']=int(Decimal(lot['quantity'])*ratio)
                owner['pending'].discard(action);rights.pop(action);close(symbol,day)
        elif kind in ('ACTION_PAY','ACTION_SHARE_CREDIT'):
            action=event['action_id'];right=rights.pop(action,None)
            if right is None:
                if qty or event['cash_delta_cents']:invalid('权益到账缺少记录')
                continue
            owner=right['owner'];owner['event_ids'].append(eid)
            if kind=='ACTION_SHARE_CREDIT':
                for lot in lots.get(symbol,[]):
                    if lot['source_event_id'] in {e['event_id'] for e in events if e.get('action_id')==action and e['event_type']=='ACTION_EX_SHARES'}:lot['pending']=False
            owner['pending'].discard(action);close(symbol,day)

    if final is not None:
        expected_quantities={p['symbol']:p['quantity'] for p in final['positions']}
        for symbol in set(lots)|set(expected_quantities):
            if quantity(symbol,False)!=expected_quantities.get(symbol,0) or quantity(symbol,True)!=final.get('receivable_shares',{}).get(symbol,0):invalid('截止批次数量与权威估值检查点不一致')
    positions=[]
    marks={p['symbol']:p['mark_cents'] for p in final['positions']} if final else {}
    nav=next((p for p in reversed(report.get('nav',[])) if p['date']<=end_date),{})
    nav_positions={p['symbol']:p for p in nav.get('positions',[])}
    for symbol in sorted(set(lots)|set(active)):
        current=[l for l in lots.get(symbol,[]) if l['quantity']];q=quantity(symbol,False);pending=quantity(symbol,True)
        if not q and not pending and symbol not in active:continue
        mark=marks.get(symbol);known=all(l['cost_cents'] is not None for l in current) and symbol not in unknown_symbols
        cost=sum(l['cost_cents'] for l in current) if known else None
        stale=final is None or final.get('valuation_status')!='CURRENT'
        value=(q+pending)*mark if mark is not None else None
        reasons=[]
        if not known:reasons.append('COST_BASIS_UNKNOWN')
        if stale:reasons.append('STALE_OR_MISSING_VALUATION')
        state=nav_positions.get(symbol,{})
        if state and (state.get('total_qty')!=q or any(type(state.get(key)) is not int or not 0<=state[key]<=q for key in ('sellable_qty','frozen_sell_qty','today_buy_qty'))):invalid('持仓显示数量与截止账本不符')
        positions.append({'symbol':symbol,'quantity':q,'pending_share_quantity':pending,
            'remaining_cost_cny':amount(cost) if cost is not None else None,'market_value_cny':amount(value) if value is not None else None,
            'unrealized_pnl_cny':amount(value-cost) if value is not None and cost is not None and not stale else None,
            'valuation_status':'STALE_OR_MISSING' if stale else 'CURRENT',
            'sellable_qty':state.get('sellable_qty'),'frozen_sell_qty':state.get('frozen_sell_qty'),'today_buy_qty':state.get('today_buy_qty'),
            'cost_authority':active.get(symbol,{}).get('cost_authority','UNKNOWN'),'reasons':reasons,
            'lots':[{key:value for key,value in l.items() if key!='cost_cents'}|{'remaining_cost_cny':amount(l['cost_cents']) if l['cost_cents'] is not None else None} for l in current]})
    def public(current):
        value={key:deepcopy(v) for key,v in current.items() if key not in ('pending','realized_cents','dividend_cents','fees_cents','reasons')}
        value.update(realized_pnl_cny=amount(current['realized_cents']) if current['realized_cents'] is not None else None,
            dividend_net_cny=amount(current['dividend_cents']),fees_cny=amount(current['fees_cents']),
            total_pnl_cny=amount(current['realized_cents']+current['dividend_cents']) if current['status']=='CLOSED' and current['realized_cents'] is not None and not current['reasons'] else None,
            pending_action_ids=sorted(current['pending']),reasons=sorted(current['reasons']))
        if current['status']=='OPEN' and not quantity(current['symbol']) and current['pending']:value['status']='FLAT_PENDING_ENTITLEMENT'
        return value
    visible=[public(c) for c in cycles if c['closed_at'] is None or c['closed_at']>=start_date]
    closed=[c for c in visible if c['status']=='CLOSED'];opened=[c for c in visible if c['status']!='CLOSED']
    eligible=[c for c in closed if c['total_pnl_cny'] is not None and not c['left_censored']]
    wins=sum(Decimal(c['total_pnl_cny'])>0 for c in eligible);losses=sum(Decimal(c['total_pnl_cny'])<0 for c in eligible)
    explanations=[]
    for signal in report.get('exit_signals',[]):
        if signal.get('date','9999')>end_date:continue
        for position in signal.get('positions',[]):
            symbol=position['symbol'];intent=signal.get('exit_id')
            orders=[o for o in report.get('orders',[]) if intent and o.get('exit_intent_id')==intent+':'+symbol]
            ids={o['order_id'] for o in orders};actual=[deepcopy(f) for f in fills.values() if f['order_id'] in ids]
            blocks=[deepcopy(b) for o in orders for b in o.get('blocks',[]) if b.get('date','9999')<=end_date]
            explanations.append({**deepcopy(position),'trigger_time':signal.get('trigger_time'),'reason_code':signal.get('reason_code'),
                'actual_fills':actual,'blocks':blocks,'remaining_position_qty':quantity(symbol),'status':'OBSERVED_CUTOFF_EVIDENCE_NOT_EXECUTION_GUARANTEE'})
    explained={item['symbol'] for item in explanations}
    for position in positions:
        if position['symbol'] not in explained:
            explanations.append({'symbol':position['symbol'],'trigger_time':None,'reason_code':'NO_TRIGGER_IN_OBSERVED_SOURCE','desired_qty':None,'eligible_qty':None,'blocked_qty':None,'blocking_reason':None,'actual_fills':[],'blocks':[],'remaining_position_qty':position['quantity']+position['pending_share_quantity'],'status':'NO_RECORDED_EXIT_DECISION_NOT_HOLD_RECOMMENDATION'})
    return {'schema_version':VERSION,'status':'UNKNOWN' if all_reasons or any(p['reasons'] for p in positions) or any(c['total_pnl_cny'] is None for c in closed) else 'AVAILABLE_RESEARCH_DIAGNOSTIC',
        'positions':positions,'open_cycles':opened,'closed_cycles':closed,
        'summary':{'closed_cycle_count':len(closed),'eligible_closed_cycle_count':len(eligible),'unknown_closed_cycle_count':len(closed)-len(eligible),'open_cycle_count':len(opened),
            'wins':wins,'losses':losses,'breakeven':len(eligible)-wins-losses,'win_rate':str(Decimal(wins)/len(eligible)) if eligible and len(eligible)==len(closed) else None,
            'denominator':'COMPLETE_NON_LEFT_CENSORED_KNOWN_COST_CYCLES_ONLY_OPEN_CYCLES_DISCLOSED'},
        'exit_explanations':explanations,'source':{'ledger_sha256':digest(report.get('ledger')),'fills_sha256':digest(report.get('fills')),'valuation_checkpoints_sha256':digest(report.get('valuation_checkpoints')),'exit_signals_sha256':digest(report.get('exit_signals')),'orders_sha256':digest(report.get('orders')),'flow_sha256':digest(flow_version.model_dump(mode='json') if hasattr(flow_version,'model_dump') else flow_version),'cost_policy':policy,'cost_policy_sha256':digest(policy),'start_date':start_date,'end_date':end_date},
        'definitions':{'cost':'FIFO_CENTS_V1_BUY_FEES_CAPITALIZED_SELL_FEES_DEDUCTED_HALF_UP_FINAL_CONSUMPTION_EXHAUSTS_REMAINDER',
            'bonus':'ZERO_INCREMENTAL_COST_BONUS_LOT_EXISTING_TOTAL_COST_PRESERVED_NOT_BROKER_TAX_BASIS',
            'split':'PROPORTIONAL_INTEGER_LOT_QUANTITY_WITH_UNCHANGED_TOTAL_COST',
            'cycle':'ZERO_TO_POSITIVE_TO_ZERO_ECONOMIC_POSITION_AND_SETTLED_RECORDED_ENTITLEMENTS',
            'cycle_scope':'LIFETIME_AMOUNTS_FOR_CYCLES_OPEN_AT_CUTOFF_OR_CLOSED_IN_REPORT_INTERVAL_NOT_PERIOD_PNL',
            'dividend':'NET_INCOME_RECOGNIZED_ON_EX_DATE_PAYMENT_NOT_SECOND_INCOME'},
        'warnings':sorted(all_reasons)+['REAL_TRADING_ELIGIBILITY_UNKNOWN','RESEARCH_COST_NOT_BROKER_VERIFIED','MONEY_NOT_CAUSAL_RETURN_ATTRIBUTION','NO_AUTOMATIC_APPROVAL','INITIAL_POSITIONS_LEFT_CENSORED_NOT_COMPLETE_CYCLE_SAMPLE']}
